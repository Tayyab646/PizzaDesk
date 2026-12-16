"""Deterministic checkout using owner-approved, single-price menu lines."""
import hashlib
import json
import re
import time
import integrations
from decimal import Decimal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders(
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL REFERENCES owners,
 thread TEXT NOT NULL UNIQUE REFERENCES customer_threads, ticket TEXT NOT NULL,
 created REAL NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS owner_orders ON orders(owner,acknowledged,id);
"""

class Line(BaseModel):
    item: str = Field(max_length=64)
    quantity: int = Field(ge=1,le=99)

class Checkout(BaseModel):
    lines: list[Line] = Field(min_length=1,max_length=60)
    name: str = Field(min_length=1,max_length=100)
    phone: str = Field(min_length=7,max_length=30)
    service: str = Field(max_length=80)
    address: str = Field(default="",max_length=350)

def menu(c,shop):
    result={}
    for row in c.execute("SELECT approved FROM menu_pages WHERE owner=? ORDER BY id",(shop,)):
        for line in row[0].splitlines():
            match=re.fullmatch(r"(.+?)\s*[-:–—]?\s*(?:Rs\.?|PKR)\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?\s*",line.strip(),re.I)
            if not match or re.search(r"\b(?:Rs\.?|PKR)\s*\d",match[1],re.I):
                continue
            name=match[1].strip()
            price=Decimal(match[2].replace(",","")+"."+(match[3] or "0"))
            if price<=0 or price>10000000:
                continue
            amount=int(price*100)
            key=hashlib.sha256(f"{name}|{amount}".encode()).hexdigest()
            result[key]={"item":key,"name":name,"unit":amount}
    return result

def register(app,database,profile,visitor,owner_id):
    @app.get("/api/shop/{shop}/checkout")
    def options(shop:int,thread=Depends(visitor)):
        with database() as c:
            row=c.execute("SELECT id,ticket FROM orders WHERE owner=? AND thread=?",(shop,thread)).fetchone()
            return {"items":[v for k,v in menu(c,shop).items() if integrations.available(c,shop,k)],"services":profile(c,shop)["services"],
                    "confirmed":{"id":row["id"],**json.loads(row["ticket"])} if row else None}

    @app.post("/api/shop/{shop}/confirm")
    def confirm(shop:int,body:Checkout,thread=Depends(visitor)):
        with database() as c:
            c.execute("BEGIN IMMEDIATE")
            previous=c.execute("SELECT id FROM orders WHERE owner=? AND thread=?",(shop,thread)).fetchone()
            if previous:
                return {"id":previous[0]}
            catalog=menu(c,shop)
            if body.service not in profile(c,shop)["services"]:
                raise HTTPException(409,"Service options changed. Reload and review your order.")
            phone=re.sub(r"[ ()-]","",body.phone)
            if not re.fullmatch(r"\+?[0-9]{7,15}",phone) or not body.name.strip():
                raise HTTPException(422,"Enter your name and complete contact number.")
            if body.service=="Home delivery" and not body.address.strip():
                raise HTTPException(422,"Enter your delivery address.")
            items=[]
            seen=set()
            for line in body.lines:
                if line.item not in catalog or line.item in seen or not integrations.available(c,shop,line.item):
                    raise HTTPException(409,"Menu changed. Reload and review the current items and prices.")
                seen.add(line.item)
                items.append({**catalog[line.item],"quantity":line.quantity})
            ticket={"name":body.name.strip(),"phone":phone,"service":body.service,
                    "address":body.address.strip() if body.service=="Home delivery" else "",
                    "items":items,"total":sum(i["unit"]*i["quantity"] for i in items)}
            oid=c.execute("INSERT INTO orders(owner,thread,ticket,created) VALUES(?,?,?,?)",
                          (shop,thread,json.dumps(ticket),time.time())).lastrowid
        integrations.order_notice(database,oid)
        return {"id":oid}

    @app.post("/api/orders/{oid}/ack")
    def acknowledge(oid:int,shop=Depends(owner_id)):
        with database() as c:
            if not c.execute("UPDATE orders SET acknowledged=1 WHERE id=? AND owner=?",(oid,shop)).rowcount:
                raise HTTPException(404,"Order unavailable.")
        return {"ok":True}

    @app.post("/api/orders/{oid}/complete")
    def complete(oid:int,shop=Depends(owner_id)):
        with database() as c:
            if not c.execute("UPDATE orders SET acknowledged=1,completed_at=COALESCE(completed_at,?) WHERE owner=? AND id=?",(time.time(),shop,oid)).rowcount:
                raise HTTPException(404,"Order unavailable.")
        return {"ok":True}

    @app.post("/api/reports/{rid}/read")
    def read_report(rid:int,shop=Depends(owner_id)):
        with database() as c:
            if not c.execute("UPDATE daily_reports SET seen=1 WHERE owner=? AND id=?",(shop,rid)).rowcount:
                raise HTTPException(404,"Report unavailable.")
        return {"ok":True}
