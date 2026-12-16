"""Meta WhatsApp Cloud API bridge and durable menu availability."""
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
import httpx
from fastapi import HTTPException, Request, Depends
from fastapi.responses import PlainTextResponse
import deepseek_agent
import faq_vectors
import pizza_ai
import orders

SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_status(owner INTEGER NOT NULL, item TEXT NOT NULL,
 available INTEGER NOT NULL DEFAULT 1, updated REAL NOT NULL,
 PRIMARY KEY(owner,item));
CREATE TABLE IF NOT EXISTS whatsapp_contacts(owner INTEGER NOT NULL, phone TEXT NOT NULL,
 thread TEXT NOT NULL UNIQUE, PRIMARY KEY(owner,phone));
CREATE TABLE IF NOT EXISTS whatsapp_events(message_id TEXT PRIMARY KEY, received REAL NOT NULL);
CREATE TABLE IF NOT EXISTS whatsapp_outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL,
 phone TEXT NOT NULL, body TEXT NOT NULL, sent REAL, attempts INTEGER NOT NULL DEFAULT 0);
"""

def env(key):
    return deepseek_agent.setting(key)

def send(phone, message):
    token, number_id = env('WHATSAPP_ACCESS_TOKEN'), env('WHATSAPP_PHONE_NUMBER_ID')
    if not token or not number_id:
        return False
    try:
        r = httpx.post(f'https://graph.facebook.com/{env("WHATSAPP_GRAPH_VERSION") or "v22.0"}/{number_id}/messages',
            headers={'Authorization':f'Bearer {token}'},
            json={'messaging_product':'whatsapp','to':phone,'type':'text','text':{'body':message[:4096]}},timeout=15)
        r.raise_for_status()
        return True
    except httpx.HTTPError:
        return False

def enqueue(c, owner, phone, message):
    if phone:
        c.execute('INSERT INTO whatsapp_outbox(owner,phone,body) VALUES(?,?,?)',(owner,phone,message))

def manager_phone(c, owner):
    row=c.execute('SELECT details FROM profiles WHERE owner_id=?',(owner,)).fetchone()
    return env('WHATSAPP_MANAGER_PHONE') or (json.loads(row[0]).get('phone','') if row else '')

def flush(database, limit=20):
    with database() as c:
        rows=c.execute('SELECT * FROM whatsapp_outbox WHERE sent IS NULL AND attempts<5 ORDER BY id LIMIT ?', (limit,)).fetchall()
    for row in rows:
        success=send(row['phone'],row['body'])
        with database() as c:
            c.execute('UPDATE whatsapp_outbox SET attempts=attempts+1, sent=? WHERE id=? AND sent IS NULL',
                      (time.time() if success else None,row['id']))

def available(c,owner,item):
    row=c.execute('SELECT available FROM stock_status WHERE owner=? AND item=?',(owner,item)).fetchone()
    return row is None or bool(row[0])

def register(app,database,current):
    @app.get('/api/stock')
    def get_stock(owner=Depends(current)):
        with database() as c:
            catalog=orders.menu(c,owner['id'])
            return [{'item':k,'name':v['name'],'available':available(c,owner['id'],k)} for k,v in catalog.items()]

    from pydantic import BaseModel
    class StockChange(BaseModel):
        item: str
        available: bool

    @app.put('/api/stock')
    def set_stock(body:StockChange,owner=Depends(current)):
        with database() as c:
            catalog=orders.menu(c,owner['id'])
            if body.item not in catalog:
                raise HTTPException(404,'Menu item not found')
            c.execute('INSERT INTO stock_status VALUES(?,?,?,?) ON CONFLICT(owner,item) DO UPDATE SET available=excluded.available,updated=excluded.updated',
                      (owner['id'],body.item,int(body.available),time.time()))
            status='back in stock' if body.available else 'OUT OF STOCK'
            enqueue(c,owner['id'],manager_phone(c,owner['id']),f'PizzaDesk stock update: {catalog[body.item]["name"]} is {status}.')
        flush(database)
        return {'ok':True}

    @app.get('/webhooks/whatsapp')
    def verify(req:Request):
        p=req.query_params
        if p.get('hub.mode')=='subscribe' and hmac.compare_digest(p.get('hub.verify_token',''),env('WHATSAPP_VERIFY_TOKEN')) and env('WHATSAPP_VERIFY_TOKEN'):
            return PlainTextResponse(p.get('hub.challenge',''))
        raise HTTPException(403,'Invalid verification token')

    @app.post('/webhooks/whatsapp')
    async def incoming(req:Request):
        raw=await req.body()
        secret=env('WHATSAPP_APP_SECRET')
        signature=req.headers.get('x-hub-signature-256','')
        if not secret or not hmac.compare_digest(signature,'sha256='+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()):
            raise HTTPException(403,'Invalid signature')
        payload=json.loads(raw)
        for entry in payload.get('entry',[]):
            for change in entry.get('changes',[]):
                value=change.get('value',{})
                if str(value.get('metadata',{}).get('phone_number_id',''))!=env('WHATSAPP_PHONE_NUMBER_ID'):
                    continue
                for msg in value.get('messages',[]):
                    if msg.get('type')!='text':
                        continue
                    mid,phone,question=msg.get('id',''),msg.get('from',''),msg.get('text',{}).get('body','').strip()[:500]
                    if not mid or not phone or not question:
                        continue
                    with database() as c:
                        if c.execute('SELECT 1 FROM whatsapp_events WHERE message_id=?',(mid,)).fetchone():
                            continue
                        c.execute('INSERT INTO whatsapp_events VALUES(?,?)',(mid,time.time()))
                    process_message(database,phone,question,mid)
        flush(database)
        return {'ok':True}

def process_message(database,phone,q,mid):
    with database() as c:
        # One WhatsApp number per deployment; shop must be selected explicitly.
        owner=int(env('WHATSAPP_SHOP_ID') or '0')
        if not c.execute('SELECT 1 FROM profiles WHERE owner_id=?',(owner,)).fetchone():
            return
        contact=c.execute('SELECT thread FROM whatsapp_contacts WHERE owner=? AND phone=?',(owner,phone)).fetchone()
        if contact:
            thread=contact[0]
        else:
            thread=hashlib.sha256(secrets.token_bytes(32)).hexdigest()
            c.execute('INSERT INTO customer_threads(token,owner) VALUES(?,?)',(thread,owner))
            c.execute('INSERT INTO whatsapp_contacts VALUES(?,?,?)',(owner,phone,thread))
        if c.execute('SELECT 1 FROM orders WHERE owner=? AND thread=?',(owner,thread)).fetchone():
            enqueue(c,owner,phone,'Your order is already confirmed. Please contact the manager for changes.')
            return
        faqs=[dict(r) for r in c.execute('SELECT id,question,answer,answer_en FROM shop_faqs WHERE owner=?',(owner,))]
        pages=[dict(r) for r in c.execute('SELECT id,approved FROM menu_pages WHERE owner=?',(owner,))]
        profile=json.loads(c.execute('SELECT details FROM profiles WHERE owner_id=?',(owner,)).fetchone()[0])
        if faq_vectors.english_query(q):
            for f in faqs:
                f['answer']=f['answer_en'] or f['answer']
        local=faq_vectors.match(c,owner,q,pizza_ai.norm(q))
    # Never promise unavailable menu items, even if an old FAQ says otherwise.
    with database() as c:
        unavailable=[v['name'] for k,v in orders.menu(c,owner).items() if not available(c,owner,k)]
    if any(name.casefold() in q.casefold() for name in unavailable):
        answer='Sorry, this item is currently out of stock: ' + ', '.join(name for name in unavailable if name.casefold() in q.casefold())
        source='Stock'
    elif local:
        answer=next(f['answer'] for f in faqs if f['id']==local[0]['id'])
        source='FAQ'
    elif deepseek_agent.configured():
        answer,source,_=deepseek_agent.run(q,faqs,pages,profile)
    else:
        answer,source=pizza_ai.answer(q,faqs,pages,profile)
    with database() as c:
        # Persist the same inbox record used by the web dashboard.
        cursor=c.execute('INSERT OR IGNORE INTO customer_questions(owner,thread,nonce,question,answer,source,pages,created,escalated) VALUES(?,?,?,?,?,?,?,?,?)',
            (owner,thread,str(uuid.uuid5(uuid.NAMESPACE_URL,mid)),q,answer,source,'[]',time.time(),int(answer is None)))
        if answer is None:
            enqueue(c,owner,phone,'I have asked the manager. We will reply shortly.')
            enqueue(c,owner,manager_phone(c,owner),f'PizzaDesk question #{cursor.lastrowid} from {phone}: {q}\nReply in the manager dashboard.')
        else:
            enqueue(c,owner,phone,answer)

def manager_reply(database,qid):
    with database() as c:
        row=c.execute('SELECT q.owner,q.answer,w.phone FROM customer_questions q JOIN whatsapp_contacts w ON w.owner=q.owner AND w.thread=q.thread WHERE q.id=?',(qid,)).fetchone()
        if row and row['answer']:
            enqueue(c,row['owner'],row['phone'],row['answer'])
    flush(database)

def order_notice(database,oid):
    with database() as c:
        row=c.execute('SELECT owner,ticket FROM orders WHERE id=?',(oid,)).fetchone()
        if not row:return
        t=json.loads(row['ticket'])
        lines='; '.join(f'{x["name"]} x{x["quantity"]}' for x in t['items'])
        message=f'PizzaDesk order #{oid}: {t["name"]}, {t["phone"]}, {t["service"]}, address: {t["address"] or "N/A"}, items: {lines}, total: PKR {t["total"]/100:.2f}'
        enqueue(c,row['owner'],manager_phone(c,row['owner']),message)
    flush(database)
