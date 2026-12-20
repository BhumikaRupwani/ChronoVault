"""Test only a disposable database and localhost chain."""
import os,tempfile,time,unittest,json,urllib.request,subprocess
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
tmp=tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"]=os.getenv("TEST_DATABASE_URL","sqlite:///"+str(Path(tmp.name)/"test.db"))
os.environ["CHRONO_ENCRYPTION_KEY"]=Fernet.generate_key().decode()
from fastapi.testclient import TestClient
from backend.main import app,db,query,CHAIN

def fixture(message="",which="one"):
    return json.loads(subprocess.run(["node","tests/wallet_fixture.mjs"],input=json.dumps({"message":message,"fixture":which}),text=True,capture_output=True,check=True).stdout)

def rpc(method,params):
    req=urllib.request.Request(os.environ["CHRONO_RPC_URL"],data=json.dumps({"jsonrpc":"2.0","method":method,"params":params,"id":1}).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req) as resp: result=json.load(resp)
    assert "error" not in result,result
    return result["result"]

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
    def link(self,headers,address,sign):
        data=self.client.post("/api/v1/wallet/challenge",headers=headers,json={"address":address})
        self.assertEqual(data.status_code,200,data.text)
        challenge=data.json()
        proof={"nonce":challenge["nonce"],"signature":sign(challenge["message"])}
        r=self.client.post("/api/v1/wallet/verify",headers=headers,json=proof)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["wallet_address"],address.lower())
        return proof
    def test_wallet_challenge_replay_and_wrong_signer(self):
        address=fixture()["address"]
        challenge=self.client.post("/api/v1/wallet/challenge",headers=self.user,json={"address":address}).json()
        wrong={"nonce":challenge["nonce"],"signature":fixture(challenge["message"],"two")["signature"]}
        self.assertEqual(self.client.post("/api/v1/wallet/verify",json=wrong,headers=self.user).status_code,400)
        right={"nonce":challenge["nonce"],"signature":fixture(challenge["message"])["signature"]}
        self.assertEqual(self.client.post("/api/v1/wallet/verify",json=right,headers=self.other).status_code,400)
        self.assertEqual(self.client.post("/api/v1/wallet/verify",json=right,headers=self.user).status_code,200)
        self.assertEqual(self.client.post("/api/v1/wallet/verify",json=right,headers=self.user).status_code,400)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.user).json()["wallet_address"],address)
        self.assertEqual(self.client.post("/api/v1/wallet/challenge",headers=self.other,json={"address":address}).status_code,409)
        self.assertEqual(self.client.post("/api/v1/wallet/challenge",headers=self.user,json={"address":fixture(which="two")["address"]}).status_code,409)
    def test_expired_wallet_challenge(self):
        address=fixture(which="expiry")["address"]
        challenge=self.client.post("/api/v1/wallet/challenge",headers=self.user,json={"address":address}).json()
        proof={"nonce":challenge["nonce"],"signature":fixture(challenge["message"],"expiry")["signature"]}
        user_id=self.client.get("/api/v1/me",headers=self.user).json()["id"]
        with db() as conn: query(conn,"UPDATE wallet_challenges SET expires=? WHERE user_id=?",(0,user_id))
        self.assertEqual(self.client.post("/api/v1/wallet/verify",headers=self.user,json=proof).status_code,400)
    @unittest.skipUnless(CHAIN,"Requires isolated local chain")
    def test_wallet_signed_capsule(self):
        address=rpc("eth_accounts",[])[1].lower()
        self.link(self.user,address,lambda m:rpc("eth_sign",[address,"0x"+m.encode().hex()]))
        p={"title":"Wallet fixture","message":"Private synthetic wallet content","unlock_at":datetime.fromtimestamp(time.time()+180,timezone.utc).isoformat()}
        r=self.client.post("/api/v1/wallet/drafts",json=p,headers=self.user)
        self.assertEqual(r.status_code,201,r.text);d=r.json();cid=d["id"]
        self.assertNotIn("cipher",d);self.assertNotIn("message",d)
        self.assertEqual(self.client.get("/api/v1/wallet/drafts",headers=self.other).json(),[])
        self.assertEqual(self.client.get("/api/v1/capsules",headers=self.user).json(),[])
        self.assertEqual(self.client.get(f"/api/v1/wallet/drafts/{cid}/transaction",headers=self.other).status_code,404)
        tx=d["transaction"]
        dummy="0x"+"1"*64
        self.assertEqual(self.client.post(f"/api/v1/wallet/drafts/{cid}/confirm",headers=self.user,json={"tx_hash":dummy}).status_code,409)
        # A real transaction from the wrong account must not create an anchor.
        wrong=rpc("eth_accounts",[])[2]
        wrong_tx=rpc("eth_sendTransaction",[{"from":wrong,"to":tx["to"],"value":"0x0"}])
        self.assertEqual(self.client.post(f"/api/v1/wallet/drafts/{cid}/confirm",headers=self.user,json={"tx_hash":wrong_tx}).status_code,409)
        hash=rpc("eth_sendTransaction",[{"from":address,"to":tx["to"],"data":tx["data"],"value":"0x0","gas":"0x50000"}])
        r=self.client.post(f"/api/v1/wallet/drafts/{cid}/confirm",headers=self.user,json={"tx_hash":hash})
        self.assertEqual(r.status_code,201,r.text);c=r.json()
        self.assertEqual(c["registrar"],address);self.assertEqual(c["tx_hash"],hash)
        self.assertEqual(self.client.get("/api/v1/wallet/drafts",headers=self.user).json(),[])
        self.assertEqual(self.client.post(f"/api/v1/wallet/drafts/{cid}/confirm",headers=self.user,json={"tx_hash":hash}).status_code,201)
        self.assertTrue(self.client.get(f"/api/v1/capsules/{cid}/verify",headers=self.user).json()["valid"])
        self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=self.user).status_code,423)
        rpc("evm_increaseTime",[200]);rpc("evm_mine",[])
        with patch("backend.main.time.time",return_value=c["unlock_at"]+1):
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=self.user).json()["message"],p["message"])
    def test_invalid_and_session(self):
        r=self.client.post("/api/v1/capsules",headers=self.user,json={"title":"X","message":"private","unlock_at":"2001-01-01T00:00:00Z"})
        self.assertEqual(r.status_code,422);self.assertNotIn("private",r.text)
        self.assertEqual(self.client.get("/api/v1/capsules").status_code,401)
        self.assertEqual(self.client.post("/api/v1/logout",headers=self.user).status_code,204)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.user).status_code,401)

if __name__=="__main__": unittest.main()
