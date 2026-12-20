"""Test only a disposable database and localhost chain."""
import os,tempfile,time,unittest,json,urllib.request
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
tmp=tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"]="sqlite:///"+str(Path(tmp.name)/"test.db")
os.environ["CHRONO_ENCRYPTION_KEY"]=Fernet.generate_key().decode()
from fastapi.testclient import TestClient
from backend.main import app,db,query,CHAIN

class VaultTests(unittest.TestCase):
    def setUp(self):
        self.ctx=TestClient(app)
        self.client=self.ctx.__enter__()
        self.user=self.signup("owner")
        self.other=self.signup("other")
    def tearDown(self):
        self.ctx.__exit__(None,None,None)
    def signup(self,label):
        r=self.client.post("/api/v1/register",json={"email":f"{label}-{time.time_ns()}@test.invalid","name":"Fictional "+label,"password":"TestOnly123!x"})
        self.assertEqual(r.status_code,201,r.text)
        return {"Authorization":"Bearer "+r.json()["token"]}
    def test_full_lifecycle(self):
        p={"title":"Fixture capsule","message":"Private fictional message","unlock_at":datetime.fromtimestamp(time.time()+15,timezone.utc).isoformat()}
        r=self.client.post("/api/v1/capsules",headers=self.user,json=p)
        self.assertEqual(r.status_code,201,r.text);cap=r.json();cid=cap["id"]
        self.assertEqual(cap["anchored"],CHAIN)
        self.assertNotIn("message",cap);self.assertNotIn("cipher",cap)
        with db() as conn:
            row=query(conn,"SELECT cipher FROM capsules WHERE id=?",(cid,)).fetchone()
            self.assertNotIn(p["message"],row["cipher"])
        self.assertEqual(self.client.get("/api/v1/capsules/"+cid+"/open",headers=self.user).status_code,423)
        self.assertEqual(self.client.get("/api/v1/capsules/"+cid+"/open",headers=self.other).status_code,404)
        self.assertEqual(self.client.get("/api/v1/capsules",headers=self.other).json(),[])
        self.assertTrue(self.client.get("/api/v1/capsules/"+cid+"/verify",headers=self.user).json()["valid"])
        if CHAIN:
            for method,params in [("evm_increaseTime",[30]),("evm_mine",[])]:
                req=urllib.request.Request(os.environ["CHRONO_RPC_URL"],data=json.dumps({"jsonrpc":"2.0","method":method,"params":params,"id":1}).encode(),headers={"Content-Type":"application/json"})
                with urllib.request.urlopen(req) as resp: self.assertNotIn("error",json.load(resp))
        # Advance only the test service clock, never an actual user clock.
        future=cap["unlock_at"]+1
        with patch("backend.main.time.time",return_value=future):
            opened=self.client.get("/api/v1/capsules/"+cid+"/open",headers=self.user)
        self.assertEqual(opened.status_code,200,opened.text);self.assertEqual(opened.json()["message"],p["message"])
        with db() as conn: query(conn,"UPDATE capsules SET cipher=? WHERE id=?",("tampered",cid))
        self.assertFalse(self.client.get("/api/v1/capsules/"+cid+"/verify",headers=self.user).json()["valid"])
        with patch("backend.main.time.time",return_value=future):
            self.assertEqual(self.client.get("/api/v1/capsules/"+cid+"/open",headers=self.user).status_code,409)
    def test_invalid_and_session(self):
        r=self.client.post("/api/v1/capsules",headers=self.user,json={"title":"X","message":"private","unlock_at":"2001-01-01T00:00:00Z"})
        self.assertEqual(r.status_code,422);self.assertNotIn("private",r.text)
        self.assertEqual(self.client.get("/api/v1/capsules").status_code,401)
        self.assertEqual(self.client.post("/api/v1/logout",headers=self.user).status_code,204)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.user).status_code,401)

if __name__=="__main__": unittest.main()
