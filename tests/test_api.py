"""Test only a disposable database and localhost chain."""
import os,tempfile,time,unittest,json,urllib.request,subprocess,base64,io,zipfile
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
        self.snapshot=rpc("evm_snapshot",[]) if CHAIN else None
        self.user=self.signup("owner")
        self.other=self.signup("other")
    def tearDown(self):
        if self.snapshot is not None: rpc("evm_revert",[self.snapshot])
        self.ctx.__exit__(None,None,None)
    def signup(self,label):
        r=self.client.post("/api/v1/register",json={"email":f"{label}-{time.time_ns()}@test.invalid","name":"Fictional "+label,"password":"TestOnly123!x"})
        self.assertEqual(r.status_code,201,r.text)
        return {"Authorization":"Bearer "+r.json()["token"]}
    def test_private_notifications_and_history(self):
        third=self.signup("unrelated")
        email=self.client.get("/api/v1/me",headers=self.other).json()["email"]
        r=self.client.post("/api/v1/capsules",headers=self.user,json={"title":"Activity fixture","message":"Fictional","recipient_email":email,"unlock_at":datetime.fromtimestamp(time.time()+120,timezone.utc).isoformat()})
        self.assertEqual(r.status_code,201,r.text)
        cap=r.json()
        endpoint="/api/v1/notifications"
        owner=self.client.get(endpoint,headers=self.user).json()
        receiver=self.client.get(endpoint,headers=self.other).json()
        self.assertEqual([n["kind"] for n in owner],["sealed"])
        self.assertEqual([n["kind"] for n in receiver],["received"])
        self.assertEqual(self.client.get(endpoint,headers=self.user).json(),owner)
        self.assertEqual(self.client.get(endpoint,headers=third).json(),[])
        self.assertEqual(self.client.post(f"{endpoint}/{owner[0]['id']}/read",headers=self.other).status_code,404)
        self.assertEqual(self.client.post(f"{endpoint}/{owner[0]['id']}/read",headers=self.user).status_code,204)
        self.assertIsNotNone(self.client.get(endpoint,headers=self.user).json()[0]["read_at"])
        with patch("backend.main.time.time",return_value=cap["unlock_at"]+1):
            for headers in (self.user,self.other):
                items=self.client.get(endpoint,headers=headers).json()
                self.assertEqual(len(items),2)
                self.assertIn("release_due",[n["kind"] for n in items])
                self.assertEqual(self.client.get(endpoint,headers=headers).json(),items)
                self.assertEqual(self.client.post(endpoint+"/read-all",headers=headers).status_code,204)
                self.assertTrue(all(n["read_at"] is not None for n in self.client.get(endpoint,headers=headers).json()))
        for headers in (self.user,self.other):
            history=self.client.get("/api/v1/history",headers=headers).json()
            self.assertEqual(len(history),int(CHAIN))
            if CHAIN: self.assertEqual(history[0]["tx_hash"],cap["tx_hash"])
        self.assertEqual(self.client.get("/api/v1/history",headers=third).json(),[])
        self.assertEqual(self.client.get(endpoint).status_code,401)
        self.assertEqual(self.client.get("/api/v1/history").status_code,401)

    @unittest.skipIf(CHAIN,"Uses unanchored test database with mocked Sepolia adapter")
    def test_sepolia_public_mode(self):
        from backend import main
        address=fixture(which="sepolia")["address"]
        contract="0x"+"b"*40
        with patch.object(main,"PRODUCTION",True),patch.object(main,"CHAIN",True),patch.object(main,"CHAIN_MODE","sepolia"),patch.object(main,"CHAIN_ID",11155111),patch.object(main,"DEMO_PER_USER",2),patch.object(main,"rate_allowed",return_value=True),patch.dict(os.environ,{"CHRONO_CONTRACT_ADDRESS":contract}),patch.object(main,"chain_call",return_value={"chain_id":11155111,"to":contract,"data":"0x1234"}) as chain:
            self.link(self.user,address,lambda m:fixture(m,"sepolia")["signature"])
            body={"title":"Fictional Sepolia","message":"Fixture","delay_seconds":10}
            r=self.client.post("/api/v1/capsules",headers=self.user,json=body)
            self.assertEqual(r.status_code,201,r.text)
            self.assertFalse(r.json()["anchored"])
            chain.assert_not_called()
            self.assertEqual(self.client.post("/api/v1/wallet/drafts",headers=self.user,json=body).status_code,422)
            r=self.client.post("/api/v1/wallet/drafts",headers=self.user,json=body|{"delay_seconds":600})
            self.assertEqual(r.status_code,201,r.text)
            self.assertEqual(r.json()["chain_id"],11155111)
            self.assertEqual(self.client.post("/api/v1/capsules",headers=self.user,json=body).status_code,429)

    @unittest.skipIf(CHAIN,"Public demo is intentionally unanchored")
    def test_public_demo_limits(self):
        from backend import main
        with patch.object(main,"PRODUCTION",True),patch.object(main,"DEMO_PER_USER",1),patch.object(main,"rate_allowed",return_value=True):
            bad=self.client.post("/api/v1/register",json={"name":"Fictional","email":"example@example.com","password":"TestOnlyPassword123!"})
            self.assertEqual(bad.status_code,422)
            r=self.client.post("/api/v1/register",json={"name":"Fictional","email":f"demo-{time.time_ns()}@example.test","password":"TestOnlyPassword123!"})
            self.assertEqual(r.status_code,201,r.text)
            self.assertIn("Content-Security-Policy",r.headers)
            h={"Authorization":"Bearer "+r.json()["token"]}
            body={"title":"Demo","message":"Fictional test text","unlock_at":datetime.fromtimestamp(time.time()+120,timezone.utc).isoformat()}
            file={"name":"test.pdf","media_type":"application/pdf","data":base64.b64encode(b"%PDF-1.4 fixture").decode()}
            self.assertEqual(self.client.post("/api/v1/capsules",json=body|{"message":""},headers=h).status_code,422)
            oversized=dict(file,data=base64.b64encode(b"%PDF-"+b"x"*main.DEMO_FILE).decode())
            self.assertEqual(self.client.post("/api/v1/capsules",json=body|{"attachments":[oversized]},headers=h).status_code,413)
            half=dict(file,data=base64.b64encode(b"%PDF-"+b"x"*(main.DEMO_FILES_TOTAL//2)).decode())
            self.assertEqual(self.client.post("/api/v1/capsules",json=body|{"attachments":[half,half]},headers=h).status_code,413)
            sealed=self.client.post("/api/v1/capsules",json=body|{"message":"","attachments":[file],"recipient_email":self.client.get("/api/v1/me",headers=self.other).json()["email"]},headers=h)
            self.assertEqual(sealed.status_code,201,sealed.text)
            capsule=sealed.json()
            self.assertEqual(capsule["attachment_count"],1)
            self.assertNotIn("test.pdf",sealed.text)
            path=f"/api/v1/capsules/{capsule['id']}/attachments/0"
            self.assertEqual(self.client.get(path,headers=h).status_code,423)
            self.assertEqual(self.client.get(path,headers=self.other).status_code,423)
            self.assertEqual(self.client.get(path,headers=self.user).status_code,404)
            with patch("backend.main.time.time",return_value=capsule["unlock_at"]+1):
                for viewer in (h,self.other):
                    response=self.client.get(path,headers=viewer)
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(response.content,b"%PDF-1.4 fixture")
                    self.assertIn("attachment;",response.headers["Content-Disposition"])
                opened=self.client.get(f"/api/v1/capsules/{capsule['id']}/open",headers=h).json()
                self.assertEqual(opened["message"],"")
                self.assertEqual(opened["attachments"][0]["name"],"test.pdf")
                self.assertEqual(self.client.get(path,headers=self.user).status_code,404)
            self.assertEqual(self.client.post("/api/v1/capsules",json=body,headers=h).status_code,429)
            self.assertEqual(self.client.post("/api/v1/login",content=b"x"*70000,headers={"Content-Type":"application/json"}).status_code,413)
            self.assertEqual(self.client.post("/api/v1/wallet/challenge",json={"address":"0x"+"a"*40},headers=h).status_code,503)
            with patch.object(main,"DEMO_USERS",0):
                self.assertEqual(self.client.post("/api/v1/register",json={"name":"Fictional","email":"quota@example.test","password":"TestOnlyPassword123!"}).status_code,429)
        with patch.object(main,"PRODUCTION",True),patch.object(main,"rate_allowed",return_value=False):
            blocked=self.client.get("/api/v1/capsules",headers=self.user)
            self.assertEqual(blocked.status_code,429)
            self.assertEqual(blocked.headers["Retry-After"],"60")
        with patch.object(main,"RATE_WINDOW",-1),patch.object(main,"RATE_COUNTS",{}):
            self.assertTrue(all(main.rate_allowed("/api/v1/login","test-client") for _ in range(8)))
            self.assertFalse(main.rate_allowed("/api/v1/login","test-client"))
            self.assertTrue(main.rate_allowed("/api/v1/login","other-client"))
    def test_account_recovery_and_session_revocation(self):
        email=self.client.get("/api/v1/me",headers=self.user).json()["email"]
        password="TestOnly123!x"
        second=self.client.post("/api/v1/login",json={"email":email,"password":password}).json()
        second_headers={"Authorization":"Bearer "+second["token"]}
        self.assertEqual(self.client.get("/api/v1/account/recovery",headers=self.user).json()["configured"],False)
        self.assertEqual(self.client.post("/api/v1/account/recovery-code",headers=self.user,json={"current_password":"InvalidPassword123!"}).status_code,401)
        r=self.client.post("/api/v1/account/recovery-code",headers=self.user,json={"current_password":password})
        self.assertEqual(r.status_code,200,r.text)
        first=r.json()["recovery_code"]
        self.assertTrue(self.client.get("/api/v1/account/recovery",headers=self.user).json()["configured"])
        self.assertNotIn(first,self.client.get("/api/v1/account/recovery",headers=self.user).text)
        r=self.client.post("/api/v1/account/recovery-code",headers=self.user,json={"current_password":password})
        replacement=r.json()["recovery_code"]
        self.assertNotEqual(first,replacement)
        with db() as conn:
            uid=self.client.get("/api/v1/me",headers=self.user).json()["id"]
            stored=query(conn,"SELECT code_digest FROM recovery_codes WHERE user_id=?",(uid,)).fetchone()["code_digest"]
            self.assertNotEqual(stored,replacement)
            self.assertEqual(len(stored),64)
        change={"email":email,"recovery_code":first,"password":"NewFictionalPassword123!"}
        self.assertEqual(self.client.post("/api/v1/recover",json=change).status_code,401)
        wrong_email=self.client.get("/api/v1/me",headers=self.other).json()["email"]
        self.assertEqual(self.client.post("/api/v1/recover",json=change|{"email":wrong_email,"recovery_code":replacement}).status_code,401)
        self.assertEqual(self.client.post("/api/v1/recover",json=change|{"recovery_code":replacement}).status_code,204)
        self.assertEqual(self.client.post("/api/v1/recover",json=change|{"recovery_code":replacement}).status_code,401)
        for headers in (self.user,second_headers):
            self.assertEqual(self.client.get("/api/v1/me",headers=headers).status_code,401)
        self.assertEqual(self.client.post("/api/v1/login",json={"email":email,"password":password}).status_code,401)
        response=self.client.post("/api/v1/login",json={"email":email,"password":change["password"]})
        self.assertEqual(response.status_code,200,response.text)
        h={"Authorization":"Bearer "+response.json()["token"]}
        self.assertFalse(self.client.get("/api/v1/account/recovery",headers=h).json()["configured"])
        code=self.client.post("/api/v1/account/recovery-code",headers=h,json={"current_password":change["password"]}).json()["recovery_code"]
        self.assertEqual(self.client.post("/api/v1/account/password",headers=h,json={"current_password":"InvalidPassword123!","new_password":"DifferentPassword123!"}).status_code,401)
        self.assertEqual(self.client.post("/api/v1/account/password",headers=h,json={"current_password":change["password"],"new_password":"DifferentPassword123!"}).status_code,204)
        self.assertEqual(self.client.get("/api/v1/me",headers=h).status_code,401)
        self.assertEqual(self.client.post("/api/v1/recover",json=change|{"recovery_code":code}).status_code,401)
        self.assertEqual(self.client.post("/api/v1/login",json={"email":email,"password":"DifferentPassword123!"}).status_code,200)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.other).status_code,200)

    def test_countdown_schedule(self):
        # Relative timing is resolved on the service, not from a stale client timestamp.
        body={"title":"Fictional countdown","message":"Fictional test","delay_seconds":10}
        for invalid in ({"delay_seconds":9},{"delay_seconds":0},{"delay_seconds":"10"},{"delay_seconds":10.5},{"delay_seconds":31536001},{"unlock_at":datetime.now(timezone.utc).isoformat(),"delay_seconds":10},{"delay_seconds":None}):
            result=self.client.post("/api/v1/capsules",headers=self.user,json=body|invalid)
            self.assertEqual(result.status_code,422,result.text)
        if CHAIN:
            self.assertEqual(self.client.post("/api/v1/capsules",headers=self.user,json=body).status_code,422)
            body["delay_seconds"]=60
        before=time.time()
        r=self.client.post("/api/v1/capsules",headers=self.user,json=body)
        self.assertEqual(r.status_code,201,r.text)
        cap=r.json()
        self.assertGreaterEqual(cap["unlock_at"],before+body["delay_seconds"])
        self.assertLessEqual(cap["unlock_at"],time.time()+body["delay_seconds"]+1)
        path="/api/v1/capsules/"+cap["id"]+"/open"
        self.assertEqual(self.client.get(path,headers=self.user).status_code,423)
        if CHAIN:
            rpc("evm_increaseTime",[90])
            rpc("evm_mine",[])
        with patch("backend.main.time.time",return_value=cap["unlock_at"]+1):
            opened=self.client.get(path,headers=self.user)
            self.assertEqual(opened.status_code,200,opened.text)
            self.assertEqual(opened.json()["message"],body["message"])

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
        p={"title":"Wallet fixture","message":"Private synthetic wallet content","unlock_at":datetime.fromtimestamp(time.time()+180,timezone.utc).isoformat(),"recipient_email":self.client.get("/api/v1/me",headers=self.other).json()["email"],"attachments":[{"name":"wallet.pdf","media_type":"application/pdf","data":base64.b64encode(b"%PDF-1.4\nwallet fixture").decode()}]}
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
        self.assertEqual(c["registrar"],address);self.assertEqual(c["tx_hash"],hash);self.assertEqual(c["attachment_count"],1);self.assertTrue(c["shared"]);self.assertEqual(self.client.get("/api/v1/capsules",headers=self.other).json()[0]["id"],cid)
        self.assertEqual(self.client.get("/api/v1/wallet/drafts",headers=self.user).json(),[])
        self.assertEqual(self.client.post(f"/api/v1/wallet/drafts/{cid}/confirm",headers=self.user,json={"tx_hash":hash}).status_code,201)
        self.assertTrue(self.client.get(f"/api/v1/capsules/{cid}/verify",headers=self.user).json()["valid"])
        self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=self.user).status_code,423)
        rpc("evm_increaseTime",[200]);rpc("evm_mine",[])
        with patch("backend.main.time.time",return_value=c["unlock_at"]+1):
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=self.user).json()["message"],p["message"])
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/attachments/0",headers=self.other).content,b"%PDF-1.4\nwallet fixture")
    def test_recipient_and_encrypted_attachment(self):
        recipient_email=self.client.get("/api/v1/me",headers=self.other).json()["email"]
        outsider=self.signup("outsider")
        raw=b"%PDF-1.4\nfictional attachment bytes\n%%EOF"
        file={"name":"memory.pdf","media_type":"application/pdf","data":base64.b64encode(raw).decode()}
        p={"title":"Shared memory","message":"Synthetic secret","unlock_at":datetime.fromtimestamp(time.time()+15,timezone.utc).isoformat(),"recipient_email":recipient_email,"attachments":[file]}
        r=self.client.post("/api/v1/capsules",headers=self.user,json=p)
        self.assertEqual(r.status_code,201,r.text);c=r.json();cid=c["id"]
        self.assertEqual(c["attachment_count"],1);self.assertTrue(c["shared"])
        self.assertNotIn("memory.pdf",r.text);self.assertNotIn("Synthetic secret",r.text)
        recipient=self.client.get("/api/v1/capsules",headers=self.other).json()[0]
        self.assertEqual(recipient["access"],"recipient");self.assertEqual(recipient["id"],cid)
        self.assertNotIn("recipient_id",recipient)
        prefs=f"/api/v1/capsules/{cid}/preferences"
        self.assertEqual(self.client.put(prefs,json={"category":"Goals","favorite":True},headers=self.user).status_code,200)
        self.assertEqual(self.client.put(prefs,json={"category":"Memories","favorite":False},headers=self.other).status_code,200)
        self.assertEqual(self.client.put(prefs,json={"category":"Personal","favorite":True},headers=outsider).status_code,404)
        self.assertEqual(self.client.put(prefs,json={"category":"invalid","favorite":True},headers=self.user).status_code,422)
        for headers,category,favorite in ((self.user,"Goals",True),(self.other,"Memories",False)):
            listed=self.client.get("/api/v1/capsules",headers=headers).json()[0]
            self.assertEqual((listed["category"],listed["favorite"]),(category,favorite))
            self.assertEqual((listed["commitment"],listed["unlock_at"]),(c["commitment"],c["unlock_at"]))
        self.assertEqual(self.client.get("/api/v1/capsules",headers=outsider).json(),[])
        with db() as conn:
            row=query(conn,"SELECT cipher FROM capsules WHERE id=?",(cid,)).fetchone()
            for secret in ("memory.pdf","Synthetic secret",file["data"]): self.assertNotIn(secret,row["cipher"])
        for headers in (self.user,self.other):
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=headers).status_code,423)
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/attachments/0",headers=headers).status_code,423)
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/archive",headers=headers).status_code,423)
        self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/attachments/0",headers=outsider).status_code,404)
        self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/archive",headers=outsider).status_code,404)
        self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/archive").status_code,401)
        if CHAIN:
            rpc("evm_increaseTime",[30]);rpc("evm_mine",[])
        with patch("backend.main.time.time",return_value=c["unlock_at"]+1):
            for headers in (self.user,self.other):
                opened=self.client.get(f"/api/v1/capsules/{cid}/open",headers=headers)
                self.assertEqual(opened.status_code,200,opened.text)
                self.assertEqual(opened.json()["attachments"][0]["name"],"memory.pdf")
                self.assertNotIn("data",opened.json()["attachments"][0])
                download=self.client.get(f"/api/v1/capsules/{cid}/attachments/0",headers=headers)
                self.assertEqual(download.content,raw)
                self.assertEqual(download.headers["cache-control"],"no-store")
                self.assertTrue(download.headers["content-disposition"].startswith("attachment;"))
                exported=self.client.get(f"/api/v1/capsules/{cid}/archive",headers=headers)
                self.assertEqual(exported.status_code,200,exported.text[:400] if exported.status_code!=200 else "")
                self.assertEqual(exported.headers["cache-control"],"no-store")
                with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
                    self.assertEqual(z.read("message.txt"),b"Synthetic secret")
                    self.assertEqual(z.read("attachments/01-memory.pdf"),raw)
                    self.assertEqual(json.loads(z.read("capsule.json"))["commitment"],c["commitment"])
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=outsider).status_code,404)
            # A tampered recipient index cannot authorize decryption.
            outsider_id=self.client.get("/api/v1/me",headers=outsider).json()["id"]
            with db() as conn: query(conn,"UPDATE capsules SET recipient_id=? WHERE id=?",(outsider_id,cid))
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/open",headers=outsider).status_code,409)
            self.assertEqual(self.client.get(f"/api/v1/capsules/{cid}/archive",headers=outsider).status_code,409)
    def test_attachment_validation(self):
        p={"title":"Invalid file fixture","message":"fictional","unlock_at":datetime.fromtimestamp(time.time()+180,timezone.utc).isoformat()}
        file={"name":"bad.pdf","media_type":"application/pdf","data":base64.b64encode(b"not PDF").decode()}
        for files in ([file],[dict(file,name="../escape.pdf")],[dict(file,data="@@@")],[file]*4):
            self.assertEqual(self.client.post("/api/v1/capsules",json={**p,"attachments":files},headers=self.user).status_code,422)
        self.assertEqual(self.client.post("/api/v1/capsules",json={**p,"recipient_email":"unknown@test.invalid"},headers=self.user).status_code,422)
        # Correctly typed media above the per-file byte limit is rejected.
        oversized=base64.b64encode(b"%PDF-"+b"x"*(2*1024*1024)).decode()
        self.assertIn(self.client.post("/api/v1/capsules",json={**p,"attachments":[dict(file,data=oversized)]},headers=self.user).status_code,(413,422))
        self.assertEqual(self.client.post("/api/v1/capsules",content=b"x"*(8*1024*1024+1),headers={**self.user,"content-type":"application/json"}).status_code,413)
    def test_legacy_capsule_remains_readable(self):
        from backend.main import FERNET,digest
        user_id=self.client.get("/api/v1/me",headers=self.user).json()["id"]
        cipher=FERNET.encrypt(b"Legacy fictional message").decode()
        cid=__import__("secrets").token_hex(32)
        with db() as conn:
            query(conn,"INSERT INTO capsules(id,owner_id,title,cipher,commitment,unlock_at,created_at) VALUES(?,?,?,?,?,?,?)",(cid,user_id,"Legacy",cipher,digest(cipher),int(time.time())-1,int(time.time())-10))
        result=self.client.get(f"/api/v1/capsules/{cid}/open",headers=self.user)
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()["message"],"Legacy fictional message")
        self.assertEqual(result.json()["attachments"],[])
    def test_invalid_and_session(self):
        r=self.client.post("/api/v1/capsules",headers=self.user,json={"title":"X","message":"private","unlock_at":"2001-01-01T00:00:00Z"})
        self.assertEqual(r.status_code,422);self.assertNotIn("private",r.text)
        self.assertEqual(self.client.get("/api/v1/capsules").status_code,401)
        self.assertEqual(self.client.post("/api/v1/logout",headers=self.user).status_code,204)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.user).status_code,401)

if __name__=="__main__": unittest.main()
