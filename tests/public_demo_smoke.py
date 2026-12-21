"""Run only against an empty/disposable public demo, never real user data."""
import json
import base64
import os
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from uuid import uuid4

BASE=os.getenv("CHRONO_TEST_URL","http://127.0.0.1:10000")

def call(path, data=None, token=None):
    headers={"Content-Type":"application/json"}
    if token: headers["Authorization"]="Bearer "+token
    req=urllib.request.Request(BASE+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
    try:
        response=urllib.request.urlopen(req,timeout=10)
    except urllib.error.HTTPError as error:
        response=error
    with response:
        return response.status,response.headers,response.read()

for _ in range(60):
    try:
        status,headers,raw=call("/api/v1/health")
        if status==200: break
    except OSError: pass
    time.sleep(1)
else: raise RuntimeError("Public demo did not start")
health=json.loads(raw)
assert health["public_demo"] and health["storage"]=="postgresql" and health["chain_mode"]=="unanchored",health
assert "Content-Security-Policy" in headers
status,headers,html=call("/")
assert status==200 and b'ChronoVault' in html
assert "Content-Security-Policy" in headers
assert call("/openapi.json")[0]==404
status,_,raw=call("/api/v1/register",{"name":"Fictional smoke test","email":f"test-{uuid4().hex}@example.test","password":"FictionalOnly123!"})
assert status==201,raw
token=json.loads(raw)["token"]
status,_,raw=call("/api/v1/capsules",{"title":"Demo smoke","message":"","attachments":[{"name":"sample.pdf","media_type":"application/pdf","data":base64.b64encode(b"%PDF-1.4\nSynthetic test fixture").decode()}],"unlock_at":datetime.fromtimestamp(time.time()+12,timezone.utc).isoformat()},token)
assert status==201,raw
capsule=json.loads(raw)
assert not capsule["anchored"] and capsule["tx_hash"] is None and capsule["attachment_count"]==1
assert call("/api/v1/capsules/"+capsule["id"]+"/open",token=token)[0]==423
assert call("/api/v1/capsules/"+capsule["id"]+"/attachments/0",token=token)[0]==423
status,_,raw=call("/api/v1/notifications",token=token)
assert status==200 and any(n["kind"]=="sealed" for n in json.loads(raw))
assert json.loads(call("/api/v1/history",token=token)[2])==[]
assert call("/api/v1/wallet/challenge",{"address":"0x"+"1"*40},token)[0]==503
time.sleep(max(0,capsule["unlock_at"]-time.time()+1))
status,headers,content=call("/api/v1/capsules/"+capsule["id"]+"/attachments/0",token=token)
assert status==200 and content==b"%PDF-1.4\nSynthetic test fixture"
assert "attachment;" in headers["Content-Disposition"]
print("Public demo container: encrypted file release; PostgreSQL, security headers, fictional account, unanchored time lock, notification and wallet restriction passed")
