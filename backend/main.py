"""ChronoVault V0.2: trusted off-chain encrypted vault + optional local chain."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import time
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parents[1]
DATABASE = os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'chronovault.db'}")
PG = DATABASE.startswith(("postgres://", "postgresql://"))
CHAIN = bool(os.getenv("CHRONO_CONTRACT_ADDRESS"))
KEY = os.getenv("CHRONO_ENCRYPTION_KEY")
if not KEY:
    raise RuntimeError("Set CHRONO_ENCRYPTION_KEY before starting the vault. Never commit it.")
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

@asynccontextmanager
async def lifespan(app):
    init_db()
    yield

app = FastAPI(title="ChronoVault", version="0.2.0", lifespan=lifespan)

@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response

def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1)
    return salt+":"+key.hex()

def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def new_session(conn, user):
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

class Register(Credentials):
    name: str = Field(min_length=2,max_length=80)

class CapsuleInput(BaseModel):
    title: str = Field(min_length=1,max_length=120)
    message: str = Field(min_length=1,max_length=10000)
    unlock_at: datetime
    @field_validator("unlock_at")
    @classmethod
    def validate_date(cls,v):
        if v.tzinfo is None: raise ValueError("Include the time zone")
        if v.timestamp() < time.time()+2: raise ValueError("Choose a future unlock time")
        return v.astimezone(timezone.utc)

@app.get("/api/v1/health")
def health():
    return {"status":"ok","version":"0.2.0","storage":"postgresql" if PG else "sqlite","chain_mode":"local-chain" if CHAIN else "unanchored","chain_id":31337 if CHAIN else None,"contract":os.getenv("CHRONO_CONTRACT_ADDRESS") if CHAIN else None}

@app.post("/api/v1/register",status_code=201)
def register(data:Register):
    user={"id":secrets.token_hex(16),"email":data.email,"name":data.name.strip()}
    if len(user["name"])<2: raise HTTPException(422,"Enter a name")
    with db() as conn:
        result=query(conn,"INSERT INTO users(id,email,name,password_hash) VALUES(?,?,?,?) ON CONFLICT(email) DO NOTHING",(user["id"],user["email"],user["name"],hash_password(data.password)))
        if result.rowcount!=1: raise HTTPException(409,"An account already exists for this email")
        return new_session(conn,user)

@app.post("/api/v1/login")
def login(data:Credentials):
    with db() as conn:
        user=query(conn,"SELECT * FROM users WHERE email=?",(data.email,)).fetchone()
        # Perform a hash even for missing accounts.
        stored=user["password_hash"] if user else "0"*32+":"+"0"*64
        if not hmac.compare_digest(hash_password(data.password, stored.split(":")[0]),stored) or not user:
            raise HTTPException(401,"Incorrect email or password")
        return new_session(conn,user)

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
        raise HTTPException(503,"Local blockchain unavailable. No time-lock bypass is allowed.")

def metadata(row):
    return {k:row[k] for k in ("id","title","commitment","unlock_at","created_at","tx_hash","chain_id","contract","registrar")} | {"status":"ready" if time.time()>=row["unlock_at"] else "locked","anchored":bool(row["tx_hash"])}

def owned(conn,cid,user):
    row=query(conn,"SELECT * FROM capsules WHERE id=? AND owner_id=?",(cid,user["id"])).fetchone()
    if not row: raise HTTPException(404,"Capsule not found")
    return row

@app.get("/api/v1/capsules")
def capsules(user=Depends(current_user)):
    with db() as conn:
        return [metadata(r) for r in query(conn,"SELECT * FROM capsules WHERE owner_id=? ORDER BY created_at DESC",(user["id"],)).fetchall()]

@app.post("/api/v1/capsules",status_code=201)
def create(data:CapsuleInput,user=Depends(current_user)):
    title=data.title.strip()
    if not title or not data.message.strip(): raise HTTPException(422,"Add a title and message")
    unlock=int(data.unlock_at.timestamp())
    cid=secrets.token_hex(32)
    cipher=FERNET.encrypt(data.message.encode()).decode()
    commitment=digest(cipher)
    anchor=chain_call("seal",{"id":cid,"commitment":commitment,"unlock_at":unlock}) if CHAIN else {}
    with db() as conn:
        query(conn,"INSERT INTO capsules(id,owner_id,title,cipher,commitment,unlock_at,created_at,tx_hash,chain_id,contract) VALUES(?,?,?,?,?,?,?,?,?,?)",(cid,user["id"],title,cipher,commitment,unlock,int(time.time()),anchor.get("tx_hash"),anchor.get("chain_id"),anchor.get("contract")))
        return metadata(owned(conn,cid,user))

@app.get("/api/v1/capsules/{cid}/verify")
def verify(cid:str,user=Depends(current_user)):
    with db() as conn:
        r=owned(conn,cid,user)
        if not hmac.compare_digest(digest(r["cipher"]),r["commitment"]): return {"valid":False,"anchored":bool(r["tx_hash"]),"detail":"Stored ciphertext does not match its commitment"}
        if not r["tx_hash"]: return {"valid":True,"anchored":False,"detail":"Local ciphertext integrity confirmed; not yet blockchain anchored"}
        if not CHAIN or r["contract"].lower()!=os.getenv("CHRONO_CONTRACT_ADDRESS","").lower(): raise HTTPException(503,"Original blockchain registry unavailable")
        rec=chain_call("verify",{"id":cid,"registrar":r["registrar"]})
        valid=rec["commitment"]==r["commitment"] and rec["unlock_at"]==r["unlock_at"] and rec["registrar_matches"]
        return {"valid":valid,"anchored":True,"detail":"On-chain commitment and timestamp match" if valid else "On-chain record mismatch"}

@app.get("/api/v1/capsules/{cid}/open")
def open_capsule(cid:str,user=Depends(current_user)):
    with db() as conn:
        r=owned(conn,cid,user)
        if time.time()<r["unlock_at"]: raise HTTPException(423,"This capsule is still time-locked")
        if not hmac.compare_digest(digest(r["cipher"]),r["commitment"]): raise HTTPException(409,"Capsule integrity check failed")
        if r["tx_hash"]:
            if not CHAIN or r["contract"].lower()!=os.getenv("CHRONO_CONTRACT_ADDRESS","").lower(): raise HTTPException(503,"Original blockchain registry unavailable")
            rec=chain_call("verify",{"id":cid,"registrar":r["registrar"]})
            if rec["commitment"]!=r["commitment"] or rec["unlock_at"]!=r["unlock_at"] or not rec["registrar_matches"]: raise HTTPException(409,"On-chain commitment mismatch")
            if not rec["is_unlocked"]: raise HTTPException(423,"Blockchain clock has not reached the unlock time")
        try: return {"title":r["title"],"message":FERNET.decrypt(r["cipher"].encode()).decode()}
        except InvalidToken: raise HTTPException(409,"Capsule ciphertext cannot be authenticated")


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
    address=data.address.lower()
    if address=="0x"+"0"*40: raise HTTPException(422,"Invalid wallet address")
    if user["wallet_address"] and address!=user["wallet_address"]:
        raise HTTPException(409,"This account is already linked to a different wallet")
    nonce=secrets.token_hex(32)
    expiry=int(time.time())+300
    origin=os.getenv("CHRONO_PUBLIC_ORIGIN","http://127.0.0.1:8200")
    message=f"ChronoVault wallet ownership verification\nApplication: {origin}\nAccount: {user['id']}\nWallet: {address}\nLocal chain: 31337\nNonce: {nonce}\nExpires (UTC): {datetime.fromtimestamp(expiry,timezone.utc).isoformat()}\nThis signature links your wallet. It does not authorize a transaction or payment."
    with db() as conn:
        existing=query(conn,"SELECT user_id FROM wallet_links WHERE address=?",(address,)).fetchone()
        if existing and existing["user_id"]!=user["id"]: raise HTTPException(409,"Wallet is already linked to an account")
        query(conn,"INSERT INTO wallet_challenges(user_id,address,message,nonce,expires,used) VALUES(?,?,?,?,?,0) ON CONFLICT(user_id) DO UPDATE SET address=excluded.address,message=excluded.message,nonce=excluded.nonce,expires=excluded.expires,used=0",(user["id"],address,message,nonce,expiry))
    return {"nonce":nonce,"message":message,"expires_at":expiry}

@app.post("/api/v1/wallet/verify")
def wallet_verify(data:WalletProof,user=Depends(current_user)):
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
    return {k:row[k] for k in ("id","title","commitment","unlock_at","created_at","registrar","chain_id","contract")}

def draft_owned(conn,cid,user):
    r=query(conn,"SELECT * FROM wallet_drafts WHERE id=? AND owner_id=?",(cid,user["id"])).fetchone()
    if not r: raise HTTPException(404,"Pending capsule not found")
    return r

def active_registry(row):
    if not CHAIN or row["contract"].lower()!=os.getenv("CHRONO_CONTRACT_ADDRESS","").lower(): raise HTTPException(503,"Original blockchain registry unavailable")

@app.get("/api/v1/wallet/drafts")
def drafts(user=Depends(current_user)):
    with db() as conn:
        return [draft_out(r) for r in query(conn,"SELECT * FROM wallet_drafts WHERE owner_id=? ORDER BY created_at DESC",(user["id"],)).fetchall()]

@app.post("/api/v1/wallet/drafts",status_code=201)
def prepare_wallet_capsule(data:CapsuleInput,user=Depends(current_user)):
    if not user["wallet_address"]: raise HTTPException(403,"Link a wallet first")
    if not CHAIN: raise HTTPException(503,"Local blockchain is not configured")
    if data.unlock_at.timestamp()<time.time()+60: raise HTTPException(422,"Choose an unlock time at least one minute ahead")
    if not data.title.strip() or not data.message.strip(): raise HTTPException(422,"Add a title and message")
    cid=secrets.token_hex(32)
    cipher=FERNET.encrypt(data.message.encode()).decode()
    payload={"id":cid,"commitment":digest(cipher),"unlock_at":int(data.unlock_at.timestamp())}
    tx=chain_call("prepare",payload)
    with db() as conn:
        query(conn,"INSERT INTO wallet_drafts(id,owner_id,title,cipher,commitment,unlock_at,created_at,registrar,chain_id,contract) VALUES(?,?,?,?,?,?,?,?,?,?)",(cid,user["id"],data.title.strip(),cipher,payload["commitment"],payload["unlock_at"],int(time.time()),user["wallet_address"],tx["chain_id"],tx["to"]))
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
            if current["tx_hash"]==tx_hash and current["registrar"]: return metadata(current)
            raise HTTPException(409,"Capsule already sealed")
        r=draft_owned(conn,cid,user)
        active_registry(r)
        if not hmac.compare_digest(digest(r["cipher"]),r["commitment"]): raise HTTPException(409,"Draft commitment mismatch")
        payload={k:r[k] for k in ("id","commitment","unlock_at","registrar")} | {"tx_hash":tx_hash}
        result=chain_call("confirm",payload)
        if not result["valid"]: raise HTTPException(409,result["detail"])
        query(conn,"INSERT INTO capsules(id,owner_id,title,cipher,commitment,unlock_at,created_at,tx_hash,chain_id,contract,registrar) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",(r["id"],r["owner_id"],r["title"],r["cipher"],r["commitment"],r["unlock_at"],r["created_at"],tx_hash,r["chain_id"],r["contract"],r["registrar"]))
        query(conn,"DELETE FROM wallet_drafts WHERE id=? AND owner_id=?",(cid,user["id"]))
        return metadata(owned(conn,cid,user))

# No echoed validation payload (messages/passwords) in errors.
from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422,content={"detail":"Check the submitted fields, including a future unlock time and password length."})

dist=ROOT/"frontend"/"dist"
if dist.exists(): app.mount("/",StaticFiles(directory=dist,html=True),name="ui")
