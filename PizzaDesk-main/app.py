import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
import shop_tools
import asyncio
import integrations
import daily_reports
from contextlib import suppress

ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.getenv("PIZZA_DATABASE", ROOT / "data" / "pizza.sqlite3"))
COOKIE = "pizza_owner_session"


@contextmanager
def database():
    con = sqlite3.connect(DATABASE, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


@asynccontextmanager
async def lifespan(app):
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with database() as con:
        con.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS owners(
                id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL, name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS profiles(
                owner_id INTEGER PRIMARY KEY REFERENCES owners(id), details TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                digest TEXT PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES owners(id), expires REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS failures(
                key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, started REAL NOT NULL);
        """)
        con.executescript(shop_tools.SCHEMA)
        if "answer_en" not in {row[1] for row in con.execute("PRAGMA table_info(shop_faqs)")} :
            con.execute("ALTER TABLE shop_faqs ADD COLUMN answer_en TEXT NOT NULL DEFAULT ''")
        shop_tools.faq_vectors.backfill(con)
        daily_reports.install(con)
        con.executescript(integrations.SCHEMA)
    task = asyncio.create_task(daily_reports.worker(database))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="PizzaDesk", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def email_format(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value


class Signup(Login):
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=10, max_length=256)

    @field_validator("name")
    @classmethod
    def name_format(cls, value):
        if not value.strip():
            raise ValueError("Enter your name.")
        return value.strip()


class Profile(BaseModel):
    shop_name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=1, max_length=40)
    address: str = Field(min_length=1, max_length=240)
    hours: str = Field(min_length=1, max_length=200)
    services: list[Literal["Pick-up", "Home delivery", "Dine-in"]] = Field(min_length=1, max_length=3)
    delivery_area: str = Field(default="", max_length=200)

    @field_validator("shop_name", "address", "hours")
    @classmethod
    def required_text(cls, value):
        if not value.strip():
            raise ValueError("This field is required.")
        return value.strip()

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, value):
        number = re.sub(r"[ ()-]", "", value.strip())
        if re.fullmatch(r"03[0-9]{9}", number):
            number = "+92" + number[1:]
        if not re.fullmatch(r"\+?[1-9][0-9]{6,14}", number):
            raise ValueError("Enter a complete number, for example 0300 1234567.")
        return "+" + number.lstrip("+")


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def session(con, owner, response):
    token = secrets.token_urlsafe(32)
    con.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    con.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), owner, time.time() + 86400))
    response.set_cookie(COOKIE, token, max_age=86400, httponly=True, samesite="strict",
                        secure=os.getenv("COOKIE_SECURE") == "1")


def current(pizza_owner_session: str = Cookie(default="")):
    with database() as con:
        row = con.execute("""SELECT o.id,o.name,o.email FROM owners o JOIN sessions s
            ON s.owner_id=o.id WHERE s.digest=? AND s.expires>?""",
                          (digest(pizza_owner_session), time.time())).fetchone()
    if not row:
        raise HTTPException(401, "Please sign in.")
    return dict(row)


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.post("/api/signup", status_code=201)
def signup(body: Signup, response: Response):
    salt = secrets.token_hex(16)
    encoded = salt + ":" + password_hash(body.password, salt)
    with database() as con:
        try:
            owner = con.execute("INSERT INTO owners(name,email,password) VALUES(?,?,?)",
                                (body.name, body.email, encoded)).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "An account already uses this email. Sign in to continue.")
        session(con, owner, response)
    return {"ok": True}


@app.post("/api/login")
def login(body: Login, req: Request, response: Response):
    now = time.time()
    key = digest(req.client.host + "|" + body.email)
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM failures WHERE started<?", (now - 900,))
        row = con.execute("SELECT attempts FROM failures WHERE key=?", (key,)).fetchone()
        if row and row[0] >= 10:
            raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
        owner = con.execute("SELECT id,password FROM owners WHERE email=?", (body.email,)).fetchone()
        salt, expected = (owner["password"] if owner else "00"*16 + ":" + "00"*64).split(":")
        valid = hmac.compare_digest(password_hash(body.password, salt), expected) and owner
        if valid:
            con.execute("DELETE FROM failures WHERE key=?", (key,))
            session(con, owner["id"], response)
        else:
            con.execute("""INSERT INTO failures VALUES(?,1,?) ON CONFLICT(key)
                DO UPDATE SET attempts=attempts+1""", (key, now))
    if not valid:
        raise HTTPException(401, "The email or password is incorrect.")
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response, pizza_owner_session: str = Cookie(default="")):
    with database() as con:
        con.execute("DELETE FROM sessions WHERE digest=?", (digest(pizza_owner_session),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(response: Response, owner=Depends(current)):
    response.headers["Cache-Control"] = "no-store"
    with database() as con:
        row = con.execute("SELECT details FROM profiles WHERE owner_id=?", (owner["id"],)).fetchone()
    return {"name": owner["name"], "email": owner["email"], "profile": json.loads(row[0]) if row else None}


@app.put("/api/profile")
def save_profile(body: Profile, owner=Depends(current)):
    if "Home delivery" in body.services and not body.delivery_area.strip():
        raise HTTPException(422, "Add the areas where your shop delivers.")
    if "Home delivery" not in body.services:
        body.delivery_area = ""
    with database() as con:
        con.execute("""INSERT INTO profiles VALUES(?,?) ON CONFLICT(owner_id)
            DO UPDATE SET details=excluded.details""", (owner["id"], body.model_dump_json()))
    return {"ok": True}


shop_tools.register(app, database, current, ROOT)
integrations.register(app, database, current)

