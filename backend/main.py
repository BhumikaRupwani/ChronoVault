"""ChronoVault V0.9: trusted off-chain encrypted vault + optional local chain."""
import base64
import binascii
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import sqlite3
import subprocess
import time
import zipfile
from typing import Literal
from threading import Lock
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[1]
DATABASE = os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'chronovault.db'}")
PG = DATABASE.startswith(("postgres://", "postgresql://"))
CHAIN = bool(os.getenv("CHRONO_CONTRACT_ADDRESS"))
PRODUCTION = os.getenv("ENVIRONMENT") == "production"
CHAIN_MODE = os.getenv("CHRONO_CHAIN_MODE", "local-chain" if CHAIN else "unanchored")
CHAIN_ID = {"local-chain":31337,"sepolia":11155111,"unanchored":None}.get(CHAIN_MODE)
if CHAIN_MODE not in ("local-chain","sepolia","unanchored") or CHAIN != (CHAIN_ID is not None):
    raise RuntimeError("Invalid chain mode or missing registry address")
if CHAIN and not re.fullmatch(r"0x[0-9a-fA-F]{40}",os.environ["CHRONO_CONTRACT_ADDRESS"]):
    raise RuntimeError("Invalid registry address")
if CHAIN_MODE=="sepolia" and PRODUCTION and not os.getenv("CHRONO_SEPOLIA_RPC_URL","").startswith("https://"):
    raise RuntimeError("Configure an HTTPS Sepolia RPC endpoint")
if PRODUCTION and (not PG or CHAIN_MODE=="local-chain"):
    raise RuntimeError("Public demo requires PostgreSQL and must not expose the local development chain.")
KEY = os.getenv("CHRONO_ENCRYPTION_KEY")
SECRET = os.getenv("CHRONO_ENCRYPTION_SECRET", "")
if not KEY and len(SECRET) >= 32:
    KEY = base64.urlsafe_b64encode(hashlib.sha256(SECRET.encode()).digest()).decode()
if not KEY:
    raise RuntimeError("Set CHRONO_ENCRYPTION_SECRET (at least 32 random characters) or a valid CHRONO_ENCRYPTION_KEY. Never commit secrets.")
FERNET = Fernet(KEY.encode())

@contextmanager
def db():
    if PG:
        import psycopg
        from psycopg.rows import dict_row
        conn = psycopg.connect(DATABASE, row_factory=dict_row)
    else:
        conn = sqlite3.connect(DATABASE.removeprefix("sqlite:///"), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def query(conn, sql, args=()):
    return conn.execute(sql.replace("?", "%s") if PG else sql, args)

def init_db():
    with db() as conn:
        for sql in (
            "CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password_hash TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), expires BIGINT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS capsules (id TEXT PRIMARY KEY, owner_id TEXT REFERENCES users(id), title TEXT NOT NULL, cipher TEXT NOT NULL, commitment TEXT NOT NULL, unlock_at BIGINT NOT NULL, created_at BIGINT NOT NULL, tx_hash TEXT, chain_id INTEGER, contract TEXT, registrar TEXT)",
            "CREATE TABLE IF NOT EXISTS wallet_links (user_id TEXT PRIMARY KEY REFERENCES users(id), address TEXT UNIQUE NOT NULL, verified_at BIGINT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS wallet_challenges (user_id TEXT PRIMARY KEY REFERENCES users(id), address TEXT NOT NULL, message TEXT NOT NULL, nonce TEXT NOT NULL, expires BIGINT NOT NULL, used INTEGER NOT NULL DEFAULT 0)",
            "CREATE TABLE IF NOT EXISTS wallet_drafts (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id), title TEXT NOT NULL, cipher TEXT NOT NULL, commitment TEXT NOT NULL, unlock_at BIGINT NOT NULL, created_at BIGINT NOT NULL, registrar TEXT NOT NULL, chain_id INTEGER NOT NULL, contract TEXT NOT NULL)"
        ): query(conn,sql)
        # Additive migration leaves all V0.1 encrypted records intact.
        if PG:
            query(conn,"ALTER TABLE capsules ADD COLUMN IF NOT EXISTS registrar TEXT")
        elif "registrar" not in {r["name"] for r in query(conn,"PRAGMA table_info(capsules)").fetchall()}:
            query(conn,"ALTER TABLE capsules ADD COLUMN registrar TEXT")
        # Legacy V0.1/V0.2 rows keep their original plaintext-in-Fernet format.
        for table in ("capsules","wallet_drafts"):
            fields=(
                ("recipient_id","TEXT REFERENCES users(id)"),
                ("payload_version","INTEGER NOT NULL DEFAULT 1"),
                ("attachment_count","INTEGER NOT NULL DEFAULT 0"),
            )
            if PG:
                for column,kind in fields:
                    query(conn,f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {kind}")
            else:
                existing={r["name"] for r in query(conn,f"PRAGMA table_info({table})").fetchall()}
                for column,kind in fields:
                    if column not in existing: query(conn,f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        query(conn,"CREATE INDEX IF NOT EXISTS idx_capsules_recipient ON capsules(recipient_id)")
        query(conn,"CREATE TABLE IF NOT EXISTS capsule_preferences (user_id TEXT NOT NULL REFERENCES users(id), capsule_id TEXT NOT NULL REFERENCES capsules(id), category TEXT NOT NULL DEFAULT 'Other', favorite INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id,capsule_id))")
        query(conn,"CREATE TABLE IF NOT EXISTS notifications (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), capsule_id TEXT NOT NULL REFERENCES capsules(id), kind TEXT NOT NULL, created_at BIGINT NOT NULL, read_at BIGINT)")
        query(conn,"CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id,created_at)")
        query(conn,"CREATE TABLE IF NOT EXISTS recovery_codes (user_id TEXT PRIMARY KEY REFERENCES users(id), code_digest TEXT NOT NULL, created_at BIGINT NOT NULL)")


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield

app = FastAPI(title="ChronoVault", version="0.9.0", lifespan=lifespan, docs_url=None if PRODUCTION else "/docs", redoc_url=None if PRODUCTION else "/redoc", openapi_url=None if PRODUCTION else "/openapi.json")

# Bound the request before JSON decoding, including chunked requests.
MAX_BODY = 8 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024
MAX_FILES_TOTAL = 5 * 1024 * 1024
DEMO_USERS = 100
DEMO_CAPSULES = 300
DEMO_PER_USER = 5
DEMO_BODY = 64 * 1024
DEMO_FILE = 1024 * 1024
DEMO_FILES_TOTAL = 1024 * 1024
DEMO_CAPSULE_BODY = 2 * 1024 * 1024
RATE_LOCK = Lock()
RATE_WINDOW = -1
RATE_COUNTS = {}

def rate_allowed(path, client):
    # Fixed, bounded minute windows. No untrusted forwarding-header parsing.
    global RATE_WINDOW
    window=int(time.monotonic()//60)
    auth=path in ("/api/v1/register","/api/v1/login","/api/v1/recover","/api/v1/account/recovery-code","/api/v1/account/password")
    rules=[("all",300),("ip:"+client,120)]
    if auth: rules += [("auth",30),("auth:"+client,8)]
    with RATE_LOCK:
        if window!=RATE_WINDOW:
            RATE_COUNTS.clear()
            RATE_WINDOW=window
        if any(RATE_COUNTS.get(k,0)>=limit for k,limit in rules): return False
        for k,_ in rules: RATE_COUNTS[k]=RATE_COUNTS.get(k,0)+1
        return True

def demo_quota(conn, user_id=None):
    # Serialize quota checks and their inserts in one DB transaction.
    if not PRODUCTION: return
    if PG: query(conn,"SELECT pg_advisory_xact_lock(51834290)")
    else: query(conn,"BEGIN IMMEDIATE")  # only used in isolated tests
    if user_id is None:
        if query(conn,"SELECT COUNT(*) AS n FROM users").fetchone()["n"]>=DEMO_USERS:
            raise HTTPException(429,"Demo account limit reached")
    else:
        if query(conn,"SELECT (SELECT COUNT(*) FROM capsules WHERE owner_id=?) + (SELECT COUNT(*) FROM wallet_drafts WHERE owner_id=?) AS n",(user_id,user_id)).fetchone()["n"]>=DEMO_PER_USER:
            raise HTTPException(429,"Demo accounts can seal up to five capsules")
        if query(conn,"SELECT (SELECT COUNT(*) FROM capsules) + (SELECT COUNT(*) FROM wallet_drafts) AS n").fetchone()["n"]>=DEMO_CAPSULES:
            raise HTTPException(429,"Demo capsule limit reached")

def demo_email(email):
    if PRODUCTION and not email.rsplit("@",1)[-1].endswith((".test",".invalid")):
        raise HTTPException(422,"Use a fictional email ending in .test or .invalid in the public demo")

class CapsuleBodyLimit:
    def __init__(self, app): self.app=app
    async def __call__(self, scope, receive, send):
        if scope["type"]!="http" or scope["method"]!="POST" or not scope["path"].startswith("/api/"):
            return await self.app(scope,receive,send)
        limit=(DEMO_CAPSULE_BODY if PRODUCTION else MAX_BODY) if scope["path"] in ("/api/v1/capsules","/api/v1/wallet/drafts") else DEMO_BODY
        raw_length=dict(scope.get("headers",[])).get(b"content-length",b"0")
        try: length=int(raw_length)
        except ValueError: length=limit+1
        async def reject():
            await JSONResponse(status_code=413,content={"detail":"Request body exceeds the allowed size limit"},headers={"Cache-Control":"no-store"})(scope,receive,send)
        if length<0 or length>limit: return await reject()
        chunks=[];size=0
        while True:
            message=await receive()
            if message["type"]=="http.disconnect": return
            chunk=message.get("body",b"");size+=len(chunk)
            if size>limit: return await reject()
            chunks.append(chunk)
            if not message.get("more_body"): break
        body=b"".join(chunks);sent=False
        async def replay():
            nonlocal sent
            if not sent:
                sent=True
                return {"type":"http.request","body":body,"more_body":False}
            return await receive()
        return await self.app(scope,replay,send)
app.add_middleware(CapsuleBodyLimit)


@app.middleware("http")
async def headers(request: Request, call_next):
    if PRODUCTION and request.url.path.startswith("/api/") and request.url.path!="/api/v1/health" and not rate_allowed(request.url.path,request.client.host if request.client else "unknown"):
        response = JSONResponse(status_code=429,content={"detail":"Demo request limit reached. Try again in a minute."},headers={"Retry-After":"60"})
    else:
        response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["X-Robots-Tag"] = "noindex, nofollow" if PRODUCTION else "noindex"
    if PRODUCTION:
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"

    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response

def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1)
    return salt+":"+key.hex()

def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def new_session(conn, user):
    query(conn,"DELETE FROM sessions WHERE expires<=?",(int(time.time()),))
    token = secrets.token_urlsafe(32)
    query(conn,"INSERT INTO sessions(digest,user_id,expires) VALUES(?,?,?)",(digest(token),user["id"],int(time.time())+86400))
    wallet=query(conn,"SELECT address FROM wallet_links WHERE user_id=?",(user["id"],)).fetchone()
    return {"token":token,"user":{"id":user["id"],"name":user["name"],"email":user["email"],"wallet_address":wallet["address"] if wallet else None}}

def current_user(request: Request):
    raw = request.headers.get("Authorization","")
    if not raw.startswith("Bearer "): raise HTTPException(401,"Sign in to continue")
    with db() as conn:
        row = query(conn,"SELECT u.id,u.name,u.email,w.address AS wallet_address FROM users u JOIN sessions s ON s.user_id=u.id LEFT JOIN wallet_links w ON w.user_id=u.id WHERE s.digest=? AND s.expires>?",(digest(raw[7:]),int(time.time()))).fetchone()
        if not row: raise HTTPException(401,"Your session expired. Sign in again.")
        return dict(row)

class Credentials(BaseModel):
    email: str = Field(min_length=3,max_length=254)
    password: str = Field(min_length=10,max_length=128)
    @field_validator("email")
    @classmethod
    def email_valid(cls, v):
        v=v.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",v): raise ValueError("Enter a valid email")
        return v

class Recovery(Credentials):
    recovery_code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")

class PasswordProof(BaseModel):
    current_password: str = Field(min_length=10,max_length=128)

class PasswordChange(PasswordProof):
    new_password: str = Field(min_length=10,max_length=128)

def locked_account(conn, column, value):
    # Serialize login, password changes, and code use. Never interpolate untrusted columns.
    assert column in ("id","email")
    if not PG: query(conn,"BEGIN IMMEDIATE")
    return query(conn,f"SELECT * FROM users WHERE {column}=?"+(" FOR UPDATE" if PG else ""),(value,)).fetchone()

def check_password(row, password):
    stored=row["password_hash"] if row else "0"*32+":"+"0"*64
    valid=hmac.compare_digest(hash_password(password,stored.split(":")[0]),stored)
    return bool(row) and valid

def replace_password(conn, user_id, password):
    query(conn,"UPDATE users SET password_hash=? WHERE id=?",(hash_password(password),user_id))
    query(conn,"DELETE FROM recovery_codes WHERE user_id=?",(user_id,))
    query(conn,"DELETE FROM sessions WHERE user_id=?",(user_id,))

class Register(Credentials):
    name: str = Field(min_length=2,max_length=80)

class AttachmentInput(BaseModel):
    name: str = Field(min_length=1,max_length=150)
    media_type: str = Field(pattern=r"^(application/pdf|image/jpeg|image/png|image/webp)$")
    data: str = Field(min_length=1,max_length=((MAX_FILE+2)//3)*4)

class CapsuleInput(BaseModel):
    title: str = Field(min_length=1,max_length=120)
    message: str = Field(default="",max_length=10000)
    unlock_at: datetime | None = None
    delay_seconds: int | None = Field(default=None,ge=10,le=31536000,strict=True)
    recipient_email: str | None = Field(default=None,max_length=254)
    attachments: list[AttachmentInput] = Field(default_factory=list,max_length=3)
    @field_validator("recipient_email")
    @classmethod
    def recipient_email_valid(cls,v):
        if not v: return None
        v=v.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",v): raise ValueError("Enter a valid recipient email")
        return v
    @field_validator("unlock_at")
    @classmethod
    def validate_date(cls,v):
        if v is None: return None
        if v.tzinfo is None: raise ValueError("Include the time zone")
        return v.astimezone(timezone.utc)
    @model_validator(mode="after")
    def schedule_choice(self):
        if (self.unlock_at is None)==(self.delay_seconds is None):
            raise ValueError("Specify either an unlock date or a countdown, not both")
        return self

@app.get("/api/v1/health")
def health():
    try:
        with db() as conn: query(conn,"SELECT 1").fetchone()
    except Exception:
        raise HTTPException(503,"Vault storage unavailable")
    return {"status":"ok","version":"0.9.0","storage":"postgresql" if PG else "sqlite","public_demo":PRODUCTION,"chain_mode":CHAIN_MODE,"chain_id":CHAIN_ID,"contract":os.getenv("CHRONO_CONTRACT_ADDRESS") if CHAIN else None}

@app.post("/api/v1/register",status_code=201)
def register(data:Register):
    demo_email(data.email)
    user={"id":secrets.token_hex(16),"email":data.email,"name":data.name.strip()}
    if len(user["name"])<2: raise HTTPException(422,"Enter a name")
    with db() as conn:
        demo_quota(conn)
        result=query(conn,"INSERT INTO users(id,email,name,password_hash) VALUES(?,?,?,?) ON CONFLICT(email) DO NOTHING",(user["id"],user["email"],user["name"],hash_password(data.password)))
        if result.rowcount!=1: raise HTTPException(409,"An account already exists for this email")
        return new_session(conn,user)

@app.post("/api/v1/login")
def login(data:Credentials):
    demo_email(data.email)
    with db() as conn:
        user=locked_account(conn,"email",data.email)
        if not check_password(user,data.password):
            raise HTTPException(401,"Incorrect email or password")
        return new_session(conn,user)

@app.get("/api/v1/account/recovery")
def recovery_status(user=Depends(current_user)):
    with db() as conn:
        row=query(conn,"SELECT created_at FROM recovery_codes WHERE user_id=?",(user["id"],)).fetchone()
        return {"configured":bool(row),"created_at":row["created_at"] if row else None}

@app.post("/api/v1/account/recovery-code")
def generate_recovery_code(data:PasswordProof,user=Depends(current_user)):
    with db() as conn:
        row=locked_account(conn,"id",user["id"])
        if not check_password(row,data.current_password): raise HTTPException(401,"Incorrect current password")
        code=secrets.token_urlsafe(32)
        query(conn,"INSERT INTO recovery_codes(user_id,code_digest,created_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET code_digest=excluded.code_digest,created_at=excluded.created_at",(user["id"],digest(code),int(time.time())))
        return {"recovery_code":code}

@app.post("/api/v1/account/password",status_code=204)
def change_password(data:PasswordChange,user=Depends(current_user)):
    with db() as conn:
        row=locked_account(conn,"id",user["id"])
        if not check_password(row,data.current_password): raise HTTPException(401,"Incorrect current password")
        if data.current_password==data.new_password: raise HTTPException(422,"Choose a different password")
        replace_password(conn,user["id"],data.new_password)

@app.post("/api/v1/recover",status_code=204)
def recover_account(data:Recovery):
    demo_email(data.email)
    with db() as conn:
        row=locked_account(conn,"email",data.email)
        record=query(conn,"SELECT code_digest FROM recovery_codes WHERE user_id=?",(row["id"],)).fetchone() if row else None
        stored=record["code_digest"] if record else "0"*64
        if not hmac.compare_digest(stored,digest(data.recovery_code)) or not record:
            raise HTTPException(401,"Invalid email or recovery code")
        replace_password(conn,row["id"],data.password)

@app.get("/api/v1/me")
def me(user=Depends(current_user)): return user

@app.post("/api/v1/logout",status_code=204)
def logout(request:Request,user=Depends(current_user)):
    with db() as conn: query(conn,"DELETE FROM sessions WHERE digest=?",(digest(request.headers["Authorization"][7:]),))

def chain_call(command, payload):
    try:
        result=subprocess.run(["node","scripts/chain.mjs",command],cwd=ROOT,input=json.dumps(payload),capture_output=True,text=True,timeout=35,check=True)
        return json.loads(result.stdout)
    except (OSError,subprocess.SubprocessError,ValueError):
        raise HTTPException(503,"Configured blockchain unavailable. No time-lock bypass is allowed.")

def metadata(row, viewer):
    return {k:row[k] for k in ("id","title","commitment","unlock_at","created_at","tx_hash","chain_id","contract","registrar","attachment_count")} | {"status":"ready" if time.time()>=row["unlock_at"] else "locked","anchored":bool(row["tx_hash"]),"shared":bool(row["recipient_id"]),"access":"owner" if row["owner_id"]==viewer else "recipient"}

def owned(conn,cid,user):
    row=query(conn,"SELECT * FROM capsules WHERE id=? AND (owner_id=? OR recipient_id=?)",(cid,user["id"],user["id"])).fetchone()
    if not row: raise HTTPException(404,"Capsule not found")
    return row

def media_matches(media,raw):
    if media=="application/pdf": return raw.startswith(b"%PDF-")
    if media=="image/jpeg": return raw.startswith(b"\xff\xd8\xff")
    if media=="image/png": return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if media=="image/webp": return len(raw)>=12 and raw[:4]==b"RIFF" and raw[8:12]==b"WEBP"
    return False

def pack_capsule(data,cid,user,wallet=False):
    title=data.title.strip()
    if not title or (not data.message.strip() and not data.attachments): raise HTTPException(422,"Add a title and a message or attachment")
    recipient=None
    if data.recipient_email:
        with db() as conn:
            row=query(conn,"SELECT id FROM users WHERE email=?",(data.recipient_email,)).fetchone()
        if not row or row["id"]==user["id"]: raise HTTPException(422,"Choose a different, registered recipient account")
        recipient=row["id"]
    attachments=[];total=0
    suffixes={"application/pdf":(".pdf",),"image/jpeg":(".jpg",".jpeg"),"image/png":(".png",),"image/webp":(".webp",)}
    for file in data.attachments:
        name=file.name.strip()
        if not name or any(ord(c)<32 or ord(c)==127 or c in "/\\" for c in name) or not name.lower().endswith(suffixes[file.media_type]):
            raise HTTPException(422,"Choose a PDF, JPEG, PNG or WEBP file with a valid file name")
        try: raw=base64.b64decode(file.data,validate=True)
        except (ValueError,binascii.Error): raise HTTPException(422,"Invalid attachment encoding")
        if not raw or len(raw)>(DEMO_FILE if PRODUCTION else MAX_FILE): raise HTTPException(413,"Each attachment must be no larger than 1 MiB in the hosted preview" if PRODUCTION else "Each attachment must be no larger than 2 MiB")
        if not media_matches(file.media_type,raw): raise HTTPException(422,"Attachment does not match its declared file type")
        total+=len(raw)
        if total>(DEMO_FILES_TOTAL if PRODUCTION else MAX_FILES_TOTAL): raise HTTPException(413,"Total attachment size must be no larger than 1 MiB in the hosted preview" if PRODUCTION else "Total attachment size must be no larger than 5 MiB")
        attachments.append({"name":name,"media_type":file.media_type,"size":len(raw),"data":base64.b64encode(raw).decode("ascii")})
    current=time.time()
    if data.delay_seconds is not None:
        if CHAIN_MODE=="local-chain" and data.delay_seconds<60:
            raise HTTPException(422,"Local blockchain capsules require a countdown of at least one minute")
        unlock=math.ceil(current)+data.delay_seconds
    else:
        unlock=int(data.unlock_at.timestamp())
        if unlock<current+2:
            raise HTTPException(422,"That date and time is too close or already past. Choose a future time, or use a countdown.")

    if wallet and CHAIN_MODE=="sepolia" and unlock<current+299: raise HTTPException(422,"Allow at least five minutes for Sepolia confirmations")
    envelope={"version":2,"id":cid,"owner_id":user["id"],"recipient_id":recipient,"title":title,"unlock_at":unlock,"message":data.message,"attachments":attachments}
    cipher=FERNET.encrypt(json.dumps(envelope,ensure_ascii=False,separators=(",",":")).encode()).decode()
    return {"title":title,"recipient_id":recipient,"attachment_count":len(attachments),"unlock_at":unlock,"cipher":cipher,"commitment":digest(cipher)}

@app.get("/api/v1/capsules")
def capsules(user=Depends(current_user)):
    with db() as conn:
        return [metadata(r,user["id"]) | {"category":r["category"],"favorite":bool(r["favorite"])} for r in query(conn,"SELECT c.id,c.owner_id,c.recipient_id,c.title,c.commitment,c.unlock_at,c.created_at,c.tx_hash,c.chain_id,c.contract,c.registrar,c.attachment_count,COALESCE(p.category,'Other') AS category,COALESCE(p.favorite,0) AS favorite FROM capsules c LEFT JOIN capsule_preferences p ON p.capsule_id=c.id AND p.user_id=? WHERE c.owner_id=? OR c.recipient_id=? ORDER BY c.created_at DESC",(user["id"],user["id"],user["id"])).fetchall()]

class CapsulePreferences(BaseModel):
    category: Literal["Personal","Goals","Memories","Education","Other"]
    favorite: bool

@app.put("/api/v1/capsules/{cid}/preferences")
def set_capsule_preferences(cid:str,data:CapsulePreferences,user=Depends(current_user)):
    with db() as conn:
        owned(conn,cid,user)
        query(conn,"INSERT INTO capsule_preferences(user_id,capsule_id,category,favorite) VALUES(?,?,?,?) ON CONFLICT(user_id,capsule_id) DO UPDATE SET category=excluded.category,favorite=excluded.favorite",(user["id"],cid,data.category,int(data.favorite)))
    return data.model_dump()


@app.get("/api/v1/notifications")
def notifications(user=Depends(current_user)):
    uid=user["id"]
    now=int(time.time())
    with db() as conn:
        records=query(conn,"SELECT id,owner_id,unlock_at FROM capsules WHERE owner_id=? OR recipient_id=?",(uid,uid)).fetchall()
        for row in records:
            kinds=["sealed" if row["owner_id"]==uid else "received"]
            if now>=row["unlock_at"]: kinds.append("release_due")
            for kind in kinds:
                nid=digest(f"{uid}:{row['id']}:{kind}")
                query(conn,"INSERT INTO notifications(id,user_id,capsule_id,kind,created_at) VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING",(nid,uid,row["id"],kind,now))
        return [dict(r) for r in query(conn,"SELECT n.id,n.capsule_id,n.kind,n.created_at,n.read_at,c.title FROM notifications n JOIN capsules c ON c.id=n.capsule_id WHERE n.user_id=? ORDER BY n.created_at DESC,n.id DESC",(uid,)).fetchall()]

@app.post("/api/v1/notifications/read-all",status_code=204)
def read_all_notifications(user=Depends(current_user)):
    with db() as conn:
        query(conn,"UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL",(int(time.time()),user["id"]))

@app.post("/api/v1/notifications/{nid}/read",status_code=204)
def read_notification(nid:str,user=Depends(current_user)):
    with db() as conn:
        row=query(conn,"SELECT id FROM notifications WHERE id=? AND user_id=?",(nid,user["id"])).fetchone()
        if not row: raise HTTPException(404,"Notification not found")
        query(conn,"UPDATE notifications SET read_at=? WHERE id=? AND user_id=? AND read_at IS NULL",(int(time.time()),nid,user["id"]))

@app.get("/api/v1/history")
def transaction_history(user=Depends(current_user)):
    with db() as conn:
        rows=query(conn,"SELECT id,owner_id,recipient_id,title,commitment,unlock_at,created_at,tx_hash,chain_id,contract,registrar,attachment_count FROM capsules WHERE (owner_id=? OR recipient_id=?) AND tx_hash IS NOT NULL ORDER BY created_at DESC",(user["id"],user["id"])).fetchall()
        return [metadata(r,user["id"]) for r in rows]

@app.post("/api/v1/capsules",status_code=201)
def create(data:CapsuleInput,user=Depends(current_user)):
    if PRODUCTION:
        if data.recipient_email: demo_email(data.recipient_email)
    cid=secrets.token_hex(32)
    packed=pack_capsule(data,cid,user)
    anchor=chain_call("seal",{"id":cid,"commitment":packed["commitment"],"unlock_at":packed["unlock_at"]}) if CHAIN_MODE=="local-chain" else {}
    with db() as conn:
        demo_quota(conn,user["id"])
        query(conn,"INSERT INTO capsules(id,owner_id,title,cipher,commitment,unlock_at,created_at,tx_hash,chain_id,contract,recipient_id,payload_version,attachment_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(cid,user["id"],packed["title"],packed["cipher"],packed["commitment"],packed["unlock_at"],int(time.time()),anchor.get("tx_hash"),anchor.get("chain_id"),anchor.get("contract"),packed["recipient_id"],2,packed["attachment_count"]))
        return metadata(owned(conn,cid,user),user["id"])

@app.get("/api/v1/capsules/{cid}/verify")
def verify(cid:str,user=Depends(current_user)):
    with db() as conn:
        r=owned(conn,cid,user)
        if not hmac.compare_digest(digest(r["cipher"]),r["commitment"]): return {"valid":False,"anchored":bool(r["tx_hash"]),"detail":"Stored ciphertext does not match its commitment"}
        if not r["tx_hash"]: return {"valid":True,"anchored":False,"detail":"Local ciphertext integrity confirmed; not yet blockchain anchored"}
        active_registry(r)
        rec=chain_call("verify",{"id":cid,"registrar":r["registrar"]})
        valid=rec["commitment"]==r["commitment"] and rec["unlock_at"]==r["unlock_at"] and rec["registrar_matches"]
        return {"valid":valid,"anchored":True,"detail":"On-chain commitment and timestamp match" if valid else "On-chain record mismatch"}

def release_payload(r,user):
    if time.time()<r["unlock_at"]: raise HTTPException(423,"This capsule is still time-locked")
    if not hmac.compare_digest(digest(r["cipher"]),r["commitment"]): raise HTTPException(409,"Capsule integrity check failed")
    if r["tx_hash"]:
        active_registry(r)
        rec=chain_call("verify",{"id":r["id"],"registrar":r["registrar"]})
        if rec["commitment"]!=r["commitment"] or rec["unlock_at"]!=r["unlock_at"] or not rec["registrar_matches"]: raise HTTPException(409,"On-chain commitment mismatch")
        if not rec["is_unlocked"]: raise HTTPException(423,"Blockchain clock has not reached the unlock time")
    try:
        plain=FERNET.decrypt(r["cipher"].encode()).decode()
        if r["payload_version"]==1:
            if r["recipient_id"] or user["id"]!=r["owner_id"]: raise HTTPException(409,"Legacy capsule authorization mismatch")
            return {"title":r["title"],"message":plain,"attachments":[]}
        payload=json.loads(plain)
        expected={"version":2,"id":r["id"],"owner_id":r["owner_id"],"recipient_id":r["recipient_id"],"title":r["title"],"unlock_at":r["unlock_at"]}
        if any(payload.get(k)!=v for k,v in expected.items()) or user["id"] not in (payload["owner_id"],payload["recipient_id"]) or len(payload["attachments"])!=r["attachment_count"]:
            raise HTTPException(409,"Capsule metadata integrity check failed")
        return payload
    except (InvalidToken,ValueError,KeyError,TypeError):
        raise HTTPException(409,"Capsule ciphertext cannot be authenticated")

@app.get("/api/v1/capsules/{cid}/open")
def open_capsule(cid:str,user=Depends(current_user)):
    with db() as conn:
        payload=release_payload(owned(conn,cid,user),user)
        return {"title":payload["title"],"message":payload["message"],"attachments":[{"index":i,"name":f["name"],"media_type":f["media_type"],"size":f["size"]} for i,f in enumerate(payload["attachments"])]}

@app.get("/api/v1/capsules/{cid}/attachments/{index}")
def get_attachment(cid:str,index:int,user=Depends(current_user)):
    with db() as conn:
        payload=release_payload(owned(conn,cid,user),user)
        if index<0 or index>=len(payload["attachments"]): raise HTTPException(404,"Attachment not found")
        f=payload["attachments"][index]
        content=base64.b64decode(f["data"],validate=True)
        return Response(content,media_type="application/octet-stream",headers={"Content-Disposition":f"attachment; filename*=UTF-8''{quote(f['name'],safe='')}","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})

@app.get("/api/v1/capsules/{cid}/archive")
def download_archive(cid:str,user=Depends(current_user)):
    with db() as conn:
        row=owned(conn,cid,user)
        payload=release_payload(row,user)
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("message.txt",payload["message"])
            archive.writestr("capsule.json",json.dumps({"title":payload["title"],"unlock_at":row["unlock_at"],"commitment":row["commitment"],"tx_hash":row["tx_hash"]},ensure_ascii=False,indent=2))
            for i,f in enumerate(payload["attachments"],1):
                # A numbered, normalized basename prevents traversal, duplicate names and platform-reserved paths.
                safe=re.sub(r"[^A-Za-z0-9._-]","_",f["name"])[:150].strip(".") or "file"
                archive.writestr(f"attachments/{i:02d}-{safe}",base64.b64decode(f["data"],validate=True))
        return Response(buffer.getvalue(),media_type="application/zip",headers={"Content-Disposition":'attachment; filename="chronovault-capsule.zip"',"Cache-Control":"no-store"})

class WalletChallenge(BaseModel):
    address: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")

class WalletProof(BaseModel):
    nonce: str = Field(pattern=r"^[0-9a-f]{64}$")
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]{130}$")

class WalletConfirmation(BaseModel):
    tx_hash: str = Field(pattern=r"^0x[0-9a-fA-F]{64}$")

def recover_wallet(message,signature):
    try:
        result=subprocess.run(["node","scripts/wallet.mjs"],cwd=ROOT,input=json.dumps({"message":message,"signature":signature}),capture_output=True,text=True,timeout=10,check=True)
        return json.loads(result.stdout).get("address")
    except (OSError,subprocess.SubprocessError,ValueError):
        raise HTTPException(503,"Wallet verifier unavailable")

@app.post("/api/v1/wallet/challenge")
def wallet_challenge(data:WalletChallenge,user=Depends(current_user)):
    if PRODUCTION and CHAIN_MODE!="sepolia": raise HTTPException(503,"Wallet connection is disabled in the public demo")
    address=data.address.lower()
    if address=="0x"+"0"*40: raise HTTPException(422,"Invalid wallet address")
    if user["wallet_address"] and address!=user["wallet_address"]:
        raise HTTPException(409,"This account is already linked to a different wallet")
    nonce=secrets.token_hex(32)
    expiry=int(time.time())+300
    origin=os.getenv("CHRONO_PUBLIC_ORIGIN","https://chronovault-bhumika.onrender.com" if PRODUCTION else "http://127.0.0.1:8200")
    message=f"ChronoVault wallet ownership verification\nApplication: {origin}\nAccount: {user['id']}\nWallet: {address}\nChain ID: {CHAIN_ID or 31337}\nNonce: {nonce}\nExpires (UTC): {datetime.fromtimestamp(expiry,timezone.utc).isoformat()}\nThis signature links your wallet. It does not authorize a transaction or payment."
    with db() as conn:
        existing=query(conn,"SELECT user_id FROM wallet_links WHERE address=?",(address,)).fetchone()
        if existing and existing["user_id"]!=user["id"]: raise HTTPException(409,"Wallet is already linked to an account")
        query(conn,"INSERT INTO wallet_challenges(user_id,address,message,nonce,expires,used) VALUES(?,?,?,?,?,0) ON CONFLICT(user_id) DO UPDATE SET address=excluded.address,message=excluded.message,nonce=excluded.nonce,expires=excluded.expires,used=0",(user["id"],address,message,nonce,expiry))
    return {"nonce":nonce,"message":message,"expires_at":expiry}

@app.post("/api/v1/wallet/verify")
def wallet_verify(data:WalletProof,user=Depends(current_user)):
    if PRODUCTION and CHAIN_MODE!="sepolia": raise HTTPException(503,"Wallet connection is disabled in the public demo")
    with db() as conn:
        challenge=query(conn,"SELECT * FROM wallet_challenges WHERE user_id=? AND nonce=? AND used=0 AND expires>?",(user["id"],data.nonce,int(time.time()))).fetchone()
        if not challenge: raise HTTPException(400,"Challenge expired or already used. Request a new one.")
        if recover_wallet(challenge["message"],data.signature)!=challenge["address"]: raise HTTPException(400,"Signature does not match the requested wallet")
        used=query(conn,"UPDATE wallet_challenges SET used=1 WHERE user_id=? AND nonce=? AND used=0 AND expires>?",(user["id"],data.nonce,int(time.time())))
        if used.rowcount!=1: raise HTTPException(400,"Challenge expired or already used")
        query(conn,"INSERT INTO wallet_links(user_id,address,verified_at) VALUES(?,?,?) ON CONFLICT DO NOTHING",(user["id"],challenge["address"],int(time.time())))
        linked=query(conn,"SELECT address FROM wallet_links WHERE user_id=?",(user["id"],)).fetchone()
        if not linked or linked["address"]!=challenge["address"]: raise HTTPException(409,"Wallet already linked to another account")
        return {"wallet_address":linked["address"]}

def draft_out(row):
    return {k:row[k] for k in ("id","title","commitment","unlock_at","created_at","registrar","chain_id","contract","attachment_count")} | {"shared":bool(row["recipient_id"])}

def draft_owned(conn,cid,user):
    r=query(conn,"SELECT * FROM wallet_drafts WHERE id=? AND owner_id=?",(cid,user["id"])).fetchone()
    if not r: raise HTTPException(404,"Pending capsule not found")
    return r

def active_registry(row):
    if not CHAIN or row["chain_id"]!=CHAIN_ID or row["contract"].lower()!=os.getenv("CHRONO_CONTRACT_ADDRESS","").lower(): raise HTTPException(503,"Original blockchain registry unavailable")

@app.get("/api/v1/wallet/drafts")
def drafts(user=Depends(current_user)):
    with db() as conn:
        return [draft_out(r) for r in query(conn,"SELECT * FROM wallet_drafts WHERE owner_id=? ORDER BY created_at DESC",(user["id"],)).fetchall()]

@app.post("/api/v1/wallet/drafts",status_code=201)
def prepare_wallet_capsule(data:CapsuleInput,user=Depends(current_user)):
    if not user["wallet_address"]: raise HTTPException(403,"Link a wallet first")
    if not CHAIN: raise HTTPException(503,"Blockchain is not configured")
    if data.recipient_email: demo_email(data.recipient_email)
    cid=secrets.token_hex(32)
    packed=pack_capsule(data,cid,user,wallet=True)
    if packed["unlock_at"]<time.time()+59: raise HTTPException(422,"Choose an unlock time at least one minute ahead for wallet confirmation")
    payload={"id":cid,"commitment":packed["commitment"],"unlock_at":packed["unlock_at"]}
    tx=chain_call("prepare",payload)
    with db() as conn:
        demo_quota(conn,user["id"])
        query(conn,"INSERT INTO wallet_drafts(id,owner_id,title,cipher,commitment,unlock_at,created_at,registrar,chain_id,contract,recipient_id,payload_version,attachment_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(cid,user["id"],packed["title"],packed["cipher"],payload["commitment"],payload["unlock_at"],int(time.time()),user["wallet_address"],tx["chain_id"],tx["to"],packed["recipient_id"],2,packed["attachment_count"]))
        return draft_out(draft_owned(conn,cid,user)) | {"transaction":tx}

@app.get("/api/v1/wallet/drafts/{cid}/transaction")
def draft_transaction(cid:str,user=Depends(current_user)):
    with db() as conn:
        r=draft_owned(conn,cid,user)
        active_registry(r)
        if time.time()>=r["unlock_at"]: raise HTTPException(409,"Unlock time has passed. Confirm a previously sent transaction instead.")
        return chain_call("prepare",{k:r[k] for k in ("id","commitment","unlock_at")})

@app.post("/api/v1/wallet/drafts/{cid}/confirm",status_code=201)
def confirm_wallet_capsule(cid:str,data:WalletConfirmation,user=Depends(current_user)):
    tx_hash=data.tx_hash.lower()
    with db() as conn:
        current=query(conn,"SELECT * FROM capsules WHERE id=? AND owner_id=?",(cid,user["id"])).fetchone()
        if current:
            if current["tx_hash"]==tx_hash and current["registrar"]: return metadata(current,user["id"])
            raise HTTPException(409,"Capsule already sealed")
        r=draft_owned(conn,cid,user)
        active_registry(r)
        if not hmac.compare_digest(digest(r["cipher"]),r["commitment"]): raise HTTPException(409,"Draft commitment mismatch")
        payload={k:r[k] for k in ("id","commitment","unlock_at","registrar")} | {"tx_hash":tx_hash}
        result=chain_call("confirm",payload)
        if not result["valid"]: raise HTTPException(409,result["detail"])
        query(conn,"INSERT INTO capsules(id,owner_id,title,cipher,commitment,unlock_at,created_at,tx_hash,chain_id,contract,registrar,recipient_id,payload_version,attachment_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",(r["id"],r["owner_id"],r["title"],r["cipher"],r["commitment"],r["unlock_at"],r["created_at"],tx_hash,r["chain_id"],r["contract"],r["registrar"],r["recipient_id"],r["payload_version"],r["attachment_count"]))
        query(conn,"DELETE FROM wallet_drafts WHERE id=? AND owner_id=?",(cid,user["id"]))
        return metadata(owned(conn,cid,user),user["id"])

# No echoed validation payload (messages/passwords) in errors.
from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422,content={"detail":"Check the submitted fields, including a future unlock time and password length."})

dist=ROOT/"frontend"/"dist"
if dist.exists(): app.mount("/",StaticFiles(directory=dist,html=True),name="ui")
