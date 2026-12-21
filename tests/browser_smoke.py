import os,json,urllib.request
from datetime import datetime,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
BASE=os.getenv("CHRONO_TEST_URL","http://127.0.0.1:8200")
chrome=os.getenv("CHROMIUM_EXECUTABLE")
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=chrome,args=["--no-sandbox","--disable-dev-shm-usage","--single-process","--no-zygote"] if chrome else [])
    page=browser.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    # Simulated injected wallet backed by a real isolated development RPC.
    # This tests the application's provider integration without real wallet keys.
    def rpc(method,params):
        request=urllib.request.Request(os.environ["CHRONO_RPC_URL"],data=json.dumps({"jsonrpc":"2.0","method":method,"params":params,"id":1}).encode(),headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(request) as response: result=json.load(response)
        assert "error" not in result,result
        return result["result"]
    wallet=rpc("eth_accounts",[])[3].lower()
    wallet_state={"wrong_chain":True,"reject_transaction":True}
    def wallet_request(args):
        method,params=args["method"],args.get("params",[])
        if method=="eth_requestAccounts": return {"result":[wallet]}
        if method=="eth_chainId": return {"result":"0x1" if wallet_state["wrong_chain"] else "0x7a69"}
        if method=="personal_sign":
            assert params[1]==wallet
            return {"result":rpc("eth_sign",[wallet,params[0]])}
        if method=="eth_sendTransaction":
            if wallet_state["reject_transaction"]:
                wallet_state["reject_transaction"]=False
                return {"error":"rejected"}
            assert params[0]["from"].lower()==wallet and params[0]["value"]=="0x0"
            return {"result":rpc(method,[dict(params[0],gas="0x50000")])}
        raise AssertionError(method)
    page.expose_function("fixtureWalletRequest",wallet_request)
    page.add_init_script("""window.ethereum={request:async args=>{const x=await window.fixtureWalletRequest(args);if(x.error){const e=new Error('Rejected');e.code=4001;throw e}return x.result}}""")
    page.goto(BASE,wait_until="networkidle")
    expect(page.get_by_role("heading",name="Preserve today. Unlock tomorrow.")).to_be_visible()
    expect(page.get_by_text("Local blockchain",exact=True)).to_be_visible()
    page.get_by_role("button",name="New capsule",exact=True).click()
    auth=page.get_by_role("dialog")
    auth.get_by_label("Full name").fill("Fictional Tester")
    auth.get_by_label("Email address").fill("fixture@chronovault.test")
    auth.get_by_label("Password").fill("TestOnlyPassword123!")
    auth.get_by_role("button",name="Create account",exact=True).click()
    expect(page.get_by_role("heading",name="Welcome, Fictional")).to_be_visible()
    page.get_by_role("button",name="New capsule",exact=True).click()
    form=page.get_by_role("dialog")
    form.get_by_label("Capsule title").fill("A letter to the future")
    form.get_by_label("Private message").fill("This is fictional testing content.")
    recipient_email="recipient@chronovault.test"
    rr=page.request.post(BASE+"/api/v1/register",data={"email":recipient_email,"name":"Fictional Recipient","password":"RecipientTest123!"})
    assert rr.status==201,rr.text()
    form.get_by_label("Recipient email (optional)").fill(recipient_email)
    upload=form.get_by_label("Choose capsule attachments")
    upload.set_input_files([{"name":"bad.txt","mimeType":"text/plain","buffer":b"not allowed"}])
    expect(form.get_by_role("alert")).to_contain_text("Choose PDF")
    upload.set_input_files([{"name":"memory.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4\nfictional file\n%%EOF"}])
    expect(form).to_contain_text("memory.pdf")
    expect(form).to_contain_text("1/3 files")

    form.get_by_role("button",name="In a week").click()
    assert form.get_by_label("Unlock date and time").input_value()
    form.get_by_label("Unlock date and time").fill((datetime.now()+timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"))
    form.get_by_role("button",name="Seal capsule",exact=True).click()
    expect(form).to_have_count(0,timeout=45000)
    card=page.locator(".capsule-card").filter(has_text="A letter to the future")
    expect(card).to_be_visible()
    expect(card).to_contain_text("On-chain receipt")
    expect(card).to_contain_text("Shared")
    expect(card).to_contain_text("1 file")
    card.click()
    modal=page.get_by_role("dialog")
    expect(modal.get_by_text("Transaction hash",exact=True)).to_be_visible()
    expect(modal.get_by_role("button",name="Open capsule")).to_be_disabled()
    with page.expect_download() as exported:
        modal.get_by_role("button",name="Add release reminder to calendar").click()
    reminder=exported.value
    assert reminder.suggested_filename=="chronovault-release.ics"
    text=reminder.path().read_text()
    assert "BEGIN:VCALENDAR" in text and "DTSTART:" in text and "A letter to the future" not in text
    expect(modal).not_to_contain_text("memory.pdf")
    modal.get_by_role("button",name="Verify integrity").click()
    expect(modal.get_by_role("status")).to_contain_text("On-chain commitment and timestamp match",timeout=45000)
    modal.get_by_role("button",name="Close").click()
    page.get_by_role("button",name="Connect wallet",exact=True).click()
    wallet_dialog=page.get_by_role("dialog",name="Connect your wallet")
    wallet_dialog.get_by_role("button",name="Connect & verify wallet").click()
    expect(wallet_dialog.get_by_role("alert")).to_contain_text("Switch your wallet")
    wallet_state["wrong_chain"]=False
    wallet_dialog.get_by_role("button",name="Connect & verify wallet").click()
    expect(wallet_dialog.get_by_role("status")).to_contain_text("Wallet ownership verified",timeout=15000)
    wallet_dialog.get_by_role("button",name="Close").click()
    page.get_by_role("button",name="New capsule",exact=True).click()
    wallet_form=page.get_by_role("dialog",name="Seal a new capsule")
    wallet_form.get_by_label("Capsule title").fill("Wallet-sealed fictional memory")
    wallet_form.get_by_label("Private message").fill("Wallet test fixture.")
    wallet_form.get_by_label("Unlock date and time").fill((datetime.now()+timedelta(minutes=7)).strftime("%Y-%m-%dT%H:%M"))
    expect(wallet_form.get_by_role("checkbox")).to_be_checked()
    wallet_form.get_by_role("button",name="Prepare wallet capsule").click()
    pending=page.get_by_role("dialog",name="Confirm wallet capsule")
    pending.get_by_role("button",name="Sign local transaction").click()
    expect(pending.get_by_role("alert")).to_contain_text("Wallet request rejected")
    pending.get_by_role("button",name="Close").click()
    expect(page.get_by_role("heading",name="Pending wallet capsules")).to_be_visible()
    page.get_by_role("button",name="Resume").click()
    pending.get_by_role("button",name="Sign local transaction").click()
    expect(pending).to_have_count(0,timeout=45000)
    wallet_card=page.locator(".capsule-card").filter(has_text="Wallet-sealed fictional memory")
    expect(wallet_card).to_be_visible()
    wallet_card.click()
    detail=page.get_by_role("dialog",name="Wallet-sealed fictional memory")
    expect(detail).to_contain_text(wallet)
    detail.get_by_role("button",name="Verify integrity").click()
    expect(detail.get_by_role("status")).to_contain_text("On-chain commitment and timestamp match",timeout=45000)
    detail.get_by_role("button",name="Close").click()
    page.get_by_role("button",name="Notifications").click()
    expect(page.get_by_role("heading",name="Notifications")).to_be_visible()
    expect(page.locator(".activity-row")).to_have_count(2)
    page.get_by_role("button",name="Mark all read").click()
    expect(page.get_by_role("button",name="Mark all read")).to_be_disabled()
    page.get_by_role("button",name="Transaction history").click()
    expect(page.get_by_role("heading",name="Transaction history")).to_be_visible()
    expect(page.get_by_role("button",name="View receipt")).to_have_count(2)
    page.get_by_role("button",name="Overview",exact=True).click()
    out=Path("test-results");out.mkdir(exist_ok=True)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(out/"dashboard.png"),full_page=True)
    page.set_viewport_size({"width":390,"height":844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(out/"mobile.png"),full_page=True)
    page.get_by_role("button",name="Open navigation").click()
    page.get_by_role("button",name="Sign out").click()
    page.set_viewport_size({"width":1440,"height":1000})
    page.get_by_role("button",name="Sign in",exact=True).last.click()
    auth=page.get_by_role("dialog")
    auth.get_by_label("Email address").fill(recipient_email)
    auth.get_by_label("Password").fill("RecipientTest123!")
    auth.get_by_role("button",name="Sign in",exact=True).click()
    expect(page.get_by_role("heading",name="Welcome, Fictional")).to_be_visible()
    page.get_by_role("button",name="Received",exact=True).click()
    received=page.locator(".capsule-card").filter(has_text="A letter to the future")
    expect(received).to_contain_text("Received")
    expect(page.locator(".capsule-card")).to_have_count(1)
    received.click()
    info=page.get_by_role("dialog")
    expect(info).to_contain_text("Received from another account")
    expect(info.get_by_role("button",name="Open capsule")).to_be_disabled()
    expect(info).not_to_contain_text("memory.pdf")
    info.get_by_role("button",name="Close").click()
    page.get_by_role("button",name="Notifications").click()
    expect(page.locator(".activity-row")).to_have_count(1)
    expect(page.locator(".activity-row")).to_contain_text("Capsule shared with you")
    page.get_by_role("button",name="Transaction history").click()
    expect(page.get_by_role("button",name="View receipt")).to_have_count(1)
    assert not errors,errors
    browser.close()
    print("Browser: registration, capsule sealing, real transaction receipt, integrity verification, locked access, mobile; wallet wrong-chain, verified signature, rejected transaction recovery, wallet receipt; attachment selection and shared recipient lock passed")
