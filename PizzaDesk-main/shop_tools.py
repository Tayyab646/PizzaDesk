import hashlib
import io
import json
import os
import secrets
import time
from uuid import UUID

from fastapi import Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

import pizza_ai
import deepseek_agent
import orders
import faq_vectors
import integrations

SCHEMA = """
CREATE TABLE IF NOT EXISTS menu_pages(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES owners, image BLOB NOT NULL,
 draft TEXT NOT NULL DEFAULT '', approved TEXT NOT NULL DEFAULT '', reader TEXT NOT NULL DEFAULT 'Unread');
CREATE TABLE IF NOT EXISTS shop_faqs(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES owners,
 question TEXT NOT NULL, normalized TEXT NOT NULL, answer TEXT NOT NULL, UNIQUE(owner, normalized));
CREATE TABLE IF NOT EXISTS customer_threads(token TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES owners);
CREATE TABLE IF NOT EXISTS customer_questions(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES owners,
 thread TEXT NOT NULL REFERENCES customer_threads, nonce TEXT NOT NULL, question TEXT NOT NULL, answer TEXT,
 source TEXT NOT NULL, pages TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL, escalated INTEGER NOT NULL,
 UNIQUE(thread,nonce));
CREATE INDEX IF NOT EXISTS pending_questions ON customer_questions(owner,escalated,answer);
CREATE TABLE IF NOT EXISTS agent_runs(question_id INTEGER PRIMARY KEY REFERENCES customer_questions(id),
 provider TEXT NOT NULL, steps TEXT NOT NULL);
""" + orders.SCHEMA + faq_vectors.SCHEMA


class FAQ(BaseModel):
    answer_en: str = Field(default="",max_length=4000)
    question: str = Field(min_length=1,max_length=500)
    answer: str = Field(min_length=1,max_length=4000)


class MenuText(BaseModel):
    text: str = Field(min_length=1,max_length=24000)


class Question(BaseModel):
    question: str = Field(min_length=1,max_length=500)
    nonce: UUID


class Reply(BaseModel):
    answer: str = Field(min_length=1,max_length=4000)
    learn: bool = False


def required(value):
    if not value.strip():
        raise HTTPException(422,"Enter text before saving.")
    return value.strip()


def faq_save(c, owner, q, a, english=""):
    q, a = required(q), required(a)
    c.execute("""INSERT INTO shop_faqs(owner,question,normalized,answer,answer_en) VALUES(?,?,?,?,?) ON CONFLICT(owner,normalized)
               DO UPDATE SET question=excluded.question,answer=excluded.answer,answer_en=excluded.answer_en""",(owner,q,pizza_ai.norm(q),a,english.strip()))
    row=c.execute("SELECT id,question FROM shop_faqs WHERE owner=? AND normalized=?", (owner,pizza_ai.norm(q))).fetchone()
    faq_vectors.index(c,row)


def profile(c,shop):
    row=c.execute("SELECT details FROM profiles WHERE owner_id=?",(shop,)).fetchone()
    if not row:
        raise HTTPException(404,"Shop profile unavailable.")
    return json.loads(row[0])


def register(app,database,current,root):
    def owner_id(owner=Depends(current)):
        with database() as c:
            profile(c,owner["id"])
        return owner["id"]

    def load_faqs(c,shop):
        return [dict(r) for r in c.execute("SELECT id,question,answer,answer_en FROM shop_faqs WHERE owner=? ORDER BY id",(shop,))]

    @app.get("/api/workspace")
    def workspace(shop=Depends(owner_id)):
        with database() as c:
            provider = "DeepSeek" if deepseek_agent.configured() else "Gemini + local matching" if deepseek_agent.setting("GEMINI_API_KEY") else "Local rules"
            return {"shop":shop,"ai":provider!="Local rules","provider":provider,"faqs":load_faqs(c,shop),
                    "runs":[{**dict(r),"steps":json.loads(r["steps"])} for r in c.execute(
                        """SELECT q.question,q.answer,q.created,r.provider,r.steps FROM agent_runs r JOIN customer_questions q
                        ON q.id=r.question_id WHERE q.owner=? ORDER BY q.id DESC LIMIT 30""",(shop,))],
                    "reports":[{**dict(r),"summary":json.loads(r["summary"])} for r in c.execute("SELECT id,day,seen,summary FROM daily_reports WHERE owner=? ORDER BY day DESC",(shop,))],
                    "orders":[{"id":r["id"],"completed_at":r["completed_at"],"acknowledged":r["acknowledged"],**json.loads(r["ticket"])} for r in c.execute("SELECT id,ticket,acknowledged,completed_at FROM orders WHERE owner=? ORDER BY id DESC",(shop,))],
                    "pages":[dict(r) for r in c.execute("SELECT id,draft,approved,reader FROM menu_pages WHERE owner=? ORDER BY id",(shop,))],
                    "questions":[dict(r) for r in c.execute("SELECT id,question,answer,created FROM customer_questions WHERE owner=? AND escalated=1 ORDER BY answer IS NOT NULL,id DESC",(shop,))]}

    @app.get("/api/pending")
    def pending(shop=Depends(owner_id)):
        with database() as c:
            row=c.execute("SELECT count(*) AS count, max(id) AS latest FROM customer_questions WHERE owner=? AND answer IS NULL AND escalated=1",(shop,)).fetchone()
            count,last=c.execute("SELECT count(*),max(id) FROM orders WHERE owner=? AND acknowledged=0",(shop,)).fetchone()
            reports,latest_report=c.execute("SELECT count(*),max(id) FROM daily_reports WHERE owner=? AND seen=0",(shop,)).fetchone()
            return {**dict(row),"reports":reports,"last_report":latest_report or 0,"orders":count,"last_order":last or 0}

    @app.post("/api/menu")
    def upload(image:UploadFile=File(...),shop=Depends(owner_id)):
        raw=image.file.read(8000001)
        if len(raw)>8000000:
            raise HTTPException(413,"Choose a photo smaller than 8 MB.")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                if img.format not in ("PNG","JPEG","WEBP") or img.width*img.height>18000000:
                    raise ValueError()
                pic=ImageOps.exif_transpose(img).convert("RGB")
                pic.thumbnail((2800,2800))
                output=io.BytesIO()
                pic.save(output,"PNG")
        except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError):
            raise HTTPException(422,"Choose a valid JPG, PNG or WebP menu photo.")
        data=output.getvalue()
        text,reader=pizza_ai.transcribe(data)
        with database() as c:
            page=c.execute("INSERT INTO menu_pages(owner,image,draft,reader) VALUES(?,?,?,?)",(shop,data,text,reader)).lastrowid
        return {"id":page}

    @app.put("/api/menu/{page}")
    def approve(page:int,body:MenuText,shop=Depends(owner_id)):
        text=required(body.text)
        with database() as c:
            if not c.execute("UPDATE menu_pages SET approved=?,draft=? WHERE owner=? AND id=?",(text,text,shop,page)).rowcount:
                raise HTTPException(404,"Menu page unavailable.")
        return {"ok":True}

    @app.delete("/api/menu/{page}")
    def remove(page:int,shop=Depends(owner_id)):
        with database() as c:
            if not c.execute("DELETE FROM menu_pages WHERE id=? AND owner=?",(page,shop)).rowcount:
                raise HTTPException(404,"Menu page unavailable.")
        return {"ok":True}

    @app.post("/api/menu/{page}/read")
    def reread(page:int,shop=Depends(owner_id)):
        with database() as c:
            row=c.execute("SELECT image FROM menu_pages WHERE owner=? AND id=?",(shop,page)).fetchone()
        if not row:
            raise HTTPException(404,"Menu page unavailable.")
        draft,reader=pizza_ai.transcribe(row[0])
        with database() as c:
            c.execute("UPDATE menu_pages SET draft=?,reader=? WHERE owner=? AND id=?",(draft,reader,shop,page))
        return {"ok":True}

    @app.post("/api/faqs")
    def add(body:FAQ,shop=Depends(owner_id)):
        with database() as c:
            faq_save(c,shop,body.question,body.answer,body.answer_en)
        return {"ok":True}

    @app.delete("/api/faqs/{fid}")
    def delete_faq(fid:int,shop=Depends(owner_id)):
        with database() as c:
            if not c.execute("DELETE FROM shop_faqs WHERE owner=? AND id=?",(shop,fid)).rowcount:
                raise HTTPException(404,"FAQ unavailable.")
        return {"ok":True}

    @app.post("/api/faqs/suggest")
    def suggestions(shop=Depends(owner_id)):
        with database() as c:
            p,faqs=profile(c,shop),load_faqs(c,shop)
        return {"questions":pizza_ai.suggest(p,faqs)}

    @app.post("/api/questions/{qid}/reply")
    def reply(qid:int,body:Reply,shop=Depends(owner_id)):
        answer=required(body.answer)
        with database() as c:
            if not c.execute("""UPDATE customer_questions SET answer=?,source='Manager' WHERE owner=?
                AND id=? AND escalated=1 AND answer IS NULL""",(answer,shop,qid)).rowcount:
                raise HTTPException(409,"This question is unavailable or already answered.")
            if body.learn:
                q=c.execute("SELECT question FROM customer_questions WHERE id=?",(qid,)).fetchone()[0]
                faq_save(c,shop,q,answer)
            run=c.execute("SELECT steps FROM agent_runs WHERE question_id=?",(qid,)).fetchone()
            if run:
                steps=json.loads(run[0])+["Manager replied"]
                if body.learn:
                    steps.append("Manager approved and saved reusable FAQ")
                c.execute("UPDATE agent_runs SET steps=? WHERE question_id=?",(json.dumps(steps),qid))
        integrations.manager_reply(database,qid)
        return {"ok":True}

    @app.get("/shop/{shop}")
    def storefront(shop:int):
        with database() as c:
            profile(c,shop)
        return FileResponse(root/"static"/"customer.html")

    @app.get("/api/shop/{shop}/photos/{page}")
    def photo(shop:int,page:int):
        with database() as c:
            row=c.execute("SELECT image FROM menu_pages WHERE owner=? AND id=?",(shop,page)).fetchone()
        if not row:
            raise HTTPException(404,"Menu photo unavailable.")
        return Response(row[0],media_type="image/png",headers={"X-Content-Type-Options":"nosniff"})

    def thread_key(req,shop):
        raw=req.cookies.get(f"pizza_chat_{shop}","")
        return hashlib.sha256(raw.encode()).hexdigest()

    @app.post("/api/shop/{shop}/start")
    def start(shop:int,req:Request,response:Response):
        with database() as c:
            p=profile(c,shop)
            if not c.execute("SELECT 1 FROM customer_threads WHERE token=? AND owner=?",(thread_key(req,shop),shop)).fetchone():
                token=secrets.token_urlsafe(32)
                c.execute("INSERT INTO customer_threads VALUES(?,?)",(hashlib.sha256(token.encode()).hexdigest(),shop))
                response.set_cookie(f"pizza_chat_{shop}",token,httponly=True,samesite="strict",secure=os.getenv("COOKIE_SECURE")=="1",path=f"/api/shop/{shop}",max_age=86400*30)
        return {"name":p["shop_name"]}

    def visitor(shop:int,req:Request):
        token=thread_key(req,shop)
        with database() as c:
            if not c.execute("SELECT 1 FROM customer_threads WHERE owner=? AND token=?",(shop,token)).fetchone():
                raise HTTPException(401,"Reload to start your conversation.")
        return token

    orders.register(app,database,profile,visitor,owner_id)

    @app.post("/api/shop/{shop}/new-order")
    def new_order(shop:int,thread=Depends(visitor)):
        with database() as c:
            if not c.execute("SELECT 1 FROM orders WHERE owner=? AND thread=?",(shop,thread)).fetchone():
                raise HTTPException(409,"Your current conversation is still open.")
        response=Response(status_code=204)
        response.delete_cookie(f"pizza_chat_{shop}",path=f"/api/shop/{shop}")
        return response

    @app.get("/api/shop/{shop}/chat")
    def history(shop:int,thread=Depends(visitor)):
        with database() as c:
            return [dict(r) for r in c.execute("SELECT question,answer,source,pages FROM customer_questions WHERE thread=? AND owner=? ORDER BY id",(thread,shop))]

    @app.post("/api/shop/{shop}/chat")
    def ask(shop:int,body:Question,thread=Depends(visitor)):
        q=required(body.question)
        nonce=str(body.nonce)
        with database() as c:
            if c.execute("SELECT 1 FROM orders WHERE owner=? AND thread=?",(shop,thread)).fetchone():
                raise HTTPException(409,"Order confirmed. Your shop manager now handles this order.")
            if c.execute("SELECT 1 FROM customer_questions WHERE thread=? AND nonce=?",(thread,nonce)).fetchone():
                return {"ok":True}
            if c.execute("SELECT count(*) FROM customer_questions WHERE thread=? AND created>?",(thread,time.time()-60)).fetchone()[0]>=12:
                raise HTTPException(429,"Please wait a minute before sending another question.")
            pages=[dict(r) for r in c.execute("SELECT id,approved FROM menu_pages WHERE owner=? ORDER BY id",(shop,))]
            faqs,p=load_faqs(c,shop),profile(c,shop)
            if faq_vectors.english_query(q):
                for entry in faqs:
                    entry["answer"]=entry["answer_en"] or entry["answer"]
            local=faq_vectors.match(c,shop,q,pizza_ai.norm(q))
        if local:
            faq,provider=local
            answer,source=next(entry["answer"] for entry in faqs if entry["id"]==faq["id"]),"FAQ"
            steps=[provider, f"Approved FAQ #{faq['id']} · 0 model calls"]
        elif deepseek_agent.configured():
            provider = "DeepSeek"
            answer,source,steps = deepseek_agent.run(q,faqs,pages,p)
        else:
            provider = "Gemini + local matching" if deepseek_agent.setting("GEMINI_API_KEY") else "Local rules"
            answer,source=pizza_ai.answer(q,faqs,pages,p)
            steps = ["Sent to manager Inbox" if answer is None else "Answered using " + source]
        ids=[pg["id"] for pg in pages] if source=="photos" else []
        with database() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT 1 FROM orders WHERE owner=? AND thread=?",(shop,thread)).fetchone():
                raise HTTPException(409,"This order has been handed to the manager.")
            saved=c.execute("INSERT OR IGNORE INTO customer_questions(owner,thread,nonce,question,answer,source,pages,created,escalated) VALUES(?,?,?,?,?,?,?,?,?)",
                      (shop,thread,nonce,q,answer,source,json.dumps(ids),time.time(),int(answer is None)))
            if saved.rowcount:
                c.execute("INSERT INTO agent_runs VALUES(?,?,?)",(saved.lastrowid,provider,json.dumps(steps)))
        return {"ok":True}

