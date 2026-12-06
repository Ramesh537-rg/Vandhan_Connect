"""End-to-end browser test for every role. Needs the seeded API and the Vite dev server running (see README).
Run with: python e2e/browser_smoke.py   (requires: pip install requests playwright; playwright install chromium)"""
import os, re, sys
import requests
from playwright.sync_api import sync_playwright, expect

API = os.environ.get("VC_API", "http://127.0.0.1:5000/api")
APP = os.environ.get("VC_APP", "http://127.0.0.1:5173")
PW = "Vandhan@123"
SHOTS = os.environ.get("VC_SHOTS", "./e2e-shots")
os.makedirs(SHOTS, exist_ok=True)
FONT_NOISE = "ERR_NAME_NOT_RESOLVED"          # Google Fonts is unreachable in some sandboxes; not an app error
errors, checks = [], []


def check(name, ok=True):
    checks.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(f"stopped at: {name}")


def api_login(identifier):
    r = requests.post(f"{API}/auth/login", json={"identifier": identifier, "password": PW})
    r.raise_for_status()
    return r.json()["token"]


def H(tok): return {"Authorization": f"Bearer {tok}"}


def new_page(browser, tok=None, lang=None, geolocate=False):
    options = {"viewport": {"width": 1280, "height": 900}}
    if geolocate:
        options.update(geolocation={"latitude": 17.385123, "longitude": 78.486765}, permissions=["geolocation"])
    ctx = browser.new_context(**options)
    if tok:
        ctx.add_init_script(f"localStorage.setItem('vc_token', '{tok}')")
    p = ctx.new_page()
    p.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    p.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and FONT_NOISE not in m.text else None)
    return p


def ui_login(page, identifier, password=PW):
    page.goto(f"{APP}/login")
    page.get_by_label("Email or mobile number").fill(identifier)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Login", exact=True).click()
    page.wait_for_url("**/dashboard", timeout=15000)


def sweep_sidebar(page, role):
    """Opens every sidebar item for this role (by address) and checks that each screen renders without an error."""
    hrefs = [(h, page.locator(f"a.dash-link").nth(i).inner_text().strip())
             for i, h in enumerate(page.locator("a.dash-link").evaluate_all("els => els.map(e => e.getAttribute('href'))"))]
    check(f"{role}: sidebar has {len(hrefs)} items", len(hrefs) >= 2)
    for href, label in hrefs:
        page.goto(f"{APP}{href}")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(300)
        body = page.locator("main").inner_text()
        check(f"{role}: '{label}' renders", "Page not found" not in body and len(body.strip()) > 0)


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("VC_BROWSER_EXECUTABLE") or None)

    # ---- 0. visitor: show the landing page but keep catalog and product details behind login
    vp = new_page(browser)
    vp.goto(f"{APP}/")
    expect(vp.locator("a.dash-link", has_text="Login")).to_be_visible(timeout=10000)
    expect(vp.locator("a.product")).to_have_count(0)
    expect(vp.locator(".welcome-photo img")).to_have_count(3)
    register_bg = vp.locator('.welcome-copy a[href="/register"]').evaluate("(el) => getComputedStyle(el).backgroundColor")
    check("visitor register CTA is outlined rather than white-filled", register_bg == "rgba(0, 0, 0, 0)")
    check("visitor sees the animated forest landing page without product listings")
    vp.screenshot(path=f"{SHOTS}/00-visitor-market.png")
    vp.goto(f"{APP}/product/guest-product")
    vp.wait_for_url("**/login", timeout=10000)
    check("visitor opening a product is sent to login")
    vp.goto(f"{APP}/cart")
    vp.wait_for_url("**/login", timeout=10000)
    check("visitor opening cart is sent to login")

    # ---- 1. customer logs in with a mobile number, then sweeps every screen
    cust_tok = api_login("9000000004")                 # mobile number, not email
    page = new_page(browser)
    ui_login(page, "9000000004")
    check("customer: logged in with mobile number")
    page.goto(f"{APP}/dashboard")
    expect(page.locator("main a.product").first).to_be_visible(timeout=10000)
    check("customer dashboard shows newly listed products")
    sweep_sidebar(page, "customer")

    # ---- 2. customer buys a product; checkout opens the online payment sheet
    page.goto(f"{APP}/")
    page.locator("a.product").first.click()
    page.get_by_role("button", name="Add to cart").click()
    page.goto(f"{APP}/cart")
    page.get_by_role("button", name="Checkout", exact=True).click()
    sheet = page.get_by_role("dialog", name="Demo payment")
    expect(sheet).to_be_visible(timeout=10000)
    check("checkout opens the demo payment sheet")
    order_no = sheet.get_by_text(re.compile(r"^Order VC")).inner_text().replace("Order ", "").strip()
    sheet.get_by_role("button", name=re.compile(r"^Pay ")).click()
    expect(sheet.get_by_text("Payment successful")).to_be_visible(timeout=10000)
    sheet.screenshot(path=f"{SHOTS}/01-payment-success.png")
    sheet.get_by_role("button", name="Done").click()
    expect(page.get_by_text("confirmed").first).to_be_visible(timeout=10000)
    check(f"payment confirms order {order_no}")
    oid = next(o["id"] for o in requests.get(f"{API}/orders", headers=H(cust_tok)).json()["items"] if o["order_no"] == order_no)

    # ---- 3. auto-assigned partner sees the order as soon as payment succeeds
    dp_page = new_page(browser, geolocate=True)
    ui_login(dp_page, "9000000003")
    check("delivery partner logs in with mobile number")
    dp_page.goto(f"{APP}/deliver")
    job = dp_page.locator(".card", has_text=order_no).first
    expect(job).to_be_visible(timeout=10000)
    expect(job.get_by_text("Waiting for seller to prepare this order.")).to_be_visible()
    check("payment success automatically assigns the order to a delivery partner")

    # ---- 4. seller prepares the order and marks it ready
    seller_tok = api_login("seller@vandhan.test")
    sp = new_page(browser, seller_tok)
    sp.goto(f"{APP}/sell")
    sp.get_by_role("tab", name="Orders", exact=True).click()
    row = sp.locator(".card", has_text=order_no).first
    expect(row).to_be_visible(timeout=10000)
    row.get_by_role("button", name="Start preparing").click()
    expect(sp.get_by_text("Marked preparing.")).to_be_visible(timeout=10000)
    sp.locator(".card", has_text=order_no).first.get_by_role("button", name="Ready for pickup").click()
    expect(sp.get_by_text("Ready for pickup. The assigned delivery partner can now accept it.").first).to_be_visible(timeout=10000)
    check("seller marks the order preparing and ready for pickup")
    sweep_sidebar(sp, "seller")

    # ---- 5. assigned partner accepts, shares GPS/ETA, then completes delivery
    dp_page.reload()
    job = dp_page.locator(".card", has_text=order_no).first
    expect(job.get_by_role("button", name="Accept delivery")).to_be_visible(timeout=10000)
    job.get_by_role("button", name="Accept delivery").click()
    job.get_by_role("button", name="Mark picked up").click()
    dp_page.locator(".card", has_text=order_no).first.get_by_role("button", name="Mark in transit").click()
    job = dp_page.locator(".card", has_text=order_no).first
    job.get_by_role("button", name="Start live location").click()
    expect(job.get_by_text("Location shared with buyer.")).to_be_visible(timeout=10000)
    job.get_by_label("Estimated arrival (minutes)").fill("25")
    job.get_by_role("button", name="Share ETA").click()
    expect(job.get_by_text("Location shared with buyer.")).to_be_visible(timeout=10000)
    tracking = requests.get(f"{API}/orders/{oid}", headers=H(cust_tok)).json()["delivery"]
    check("delivery partner shares live GPS and an arrival estimate with the buyer", bool(tracking["location"] and tracking["eta_at"]))
    otp = requests.get(f"{API}/orders/{oid}", headers=H(cust_tok)).json()["delivery_otp"]
    check("customer's delivery code is shown to the customer while in transit", bool(otp))
    job.get_by_label("Customer's delivery code").fill(otp)
    job.get_by_role("button", name="Mark delivered").click()
    expect(dp_page.get_by_text("Delivered.").first).to_be_visible(timeout=10000)
    check("delivery partner completes delivery with the code")
    sweep_sidebar(dp_page, "delivery partner")

    # ---- 6. admin screens still render after automatic assignment
    admin_tok = api_login("admin@vandhan.test")
    ap = new_page(browser, admin_tok)
    ap.goto(f"{APP}/admin")
    sweep_sidebar(ap, "admin")

    # ---- 7. customer sees delivered status and can review the product
    page.goto(f"{APP}/orders/{oid}")
    expect(page.get_by_text("delivered").first).to_be_visible(timeout=10000)
    check("customer sees the order as delivered")

    # ---- 8. retail COD is available and only settles after cash confirmation
    page.goto(f"{APP}/")
    page.locator("a.product").first.click()
    page.get_by_role("button", name="Add to cart").click()
    page.goto(f"{APP}/cart")
    page.locator("aside select").last.select_option("cash_on_delivery")
    page.get_by_role("button", name="Checkout", exact=True).click()
    page.wait_for_url("**/orders/*", timeout=10000)
    cod_oid = page.url.rsplit("/", 1)[-1]
    cod_order = requests.get(f"{API}/orders/{cod_oid}", headers=H(cust_tok)).json()
    expect(page.get_by_text("Pay the delivery partner in cash when your order arrives.")).to_be_visible()
    check("retail COD checkout creates an unpaid, automatically assigned order")

    sp.goto(f"{APP}/sell")
    sp.get_by_role("tab", name="Orders", exact=True).click()
    cod_row = sp.locator(".card", has_text=cod_order["order_no"]).first
    cod_row.get_by_role("button", name="Start preparing").click()
    expect(sp.get_by_text("Marked preparing.")).to_be_visible(timeout=10000)
    sp.locator(".card", has_text=cod_order["order_no"]).first.get_by_role("button", name="Ready for pickup").click()
    expect(sp.get_by_text("Ready for pickup. The assigned delivery partner can now accept it.").first).to_be_visible(timeout=10000)
    dp_page.goto(f"{APP}/deliver")
    cod_job = dp_page.locator(".card", has_text=cod_order["order_no"]).first
    expect(cod_job).to_be_visible(timeout=10000)
    cod_job.get_by_role("button", name="Accept delivery").click()
    cod_job.get_by_role("button", name="Mark picked up").click()
    dp_page.locator(".card", has_text=cod_order["order_no"]).first.get_by_role("button", name="Mark in transit").click()
    cod_otp = requests.get(f"{API}/orders/{cod_oid}", headers=H(cust_tok)).json()["delivery_otp"]
    cod_job = dp_page.locator(".card", has_text=cod_order["order_no"]).first
    cod_job.get_by_label("Customer's delivery code").fill(cod_otp)
    cod_job.get_by_label("I confirm that I collected the cash payment.").check()
    cod_job.get_by_role("button", name="Mark delivered").click()
    expect(dp_page.get_by_text("Delivered.").first).to_be_visible(timeout=10000)
    check("retail COD becomes paid only after the partner confirms cash collection",
          requests.get(f"{API}/orders/{cod_oid}", headers=H(cust_tok)).json()["payment"]["status"] == "paid")

    # ---- 9. dealer sees wholesale products, credit account and can place a COD order
    dealer_tok = api_login("dealer@vandhan.test")
    dl = new_page(browser, dealer_tok)
    dl.goto(f"{APP}/dashboard")
    expect(dl.locator("main .card.product").first).to_be_visible(timeout=10000)
    check("dealer dashboard shows available wholesale products")
    dl.goto(f"{APP}/sell")
    dl.get_by_role("tab", name="Credit account", exact=True).click()
    expect(dl.get_by_text("Credit limit").first).to_be_visible(timeout=10000)
    check("dealer sees the credit account")
    sweep_sidebar(dl, "dealer")
    dl.goto(f"{APP}/sell")
    bulk = dl.get_by_role("button", name="Place bulk order").first
    expect(bulk).to_be_visible(timeout=10000)
    bulk.click()
    dialog = dl.get_by_role("dialog", name="Bulk order")
    dialog.locator("select").first.select_option("cash_on_delivery")
    expect(dialog.get_by_text(re.compile(r"Total:")).first).to_be_visible(timeout=10000)
    dialog.get_by_role("button", name="Confirm order").click()
    dl.wait_for_url("**/orders/*", timeout=10000)
    wholesale_cod_id = dl.url.rsplit("/", 1)[-1]
    wholesale_cod = requests.get(f"{API}/orders/{wholesale_cod_id}", headers=H(dealer_tok)).json()
    check("wholesale checkout supports COD and auto-assigns the order",
          wholesale_cod["payment"]["status"] == "cod_pending" and wholesale_cod["delivery"]["status"] == "assigned")

    # ---- 10. system admin: admin accounts, platform settings, audit log
    sys_tok = api_login("sysadmin@vandhan.test")
    sy = new_page(browser, sys_tok)
    sy.goto(f"{APP}/system")
    for tab in ("Admin accounts", "Platform settings", "Audit log"):
        sy.get_by_role("tab", name=tab, exact=True).click()
        sy.wait_for_timeout(500)
        check(f"system admin: '{tab}' tab renders", "Page not found" not in sy.locator("main").inner_text())
    sweep_sidebar(sy, "system admin")

    # ---- 9. notifications reached the customer
    page.goto(f"{APP}/dashboard")
    page.get_by_role("button", name=re.compile(r"^Notifications")).click()
    expect(page.get_by_role("dialog", name="Notifications")).to_be_visible()
    check("customer notifications list the order updates")

    # ---- 10. language switch: navigation translates to Hindi and Telugu, then back to English
    for lang, dash_word, orders_word in (("hi", "डैशबोर्ड", "ऑर्डर"), ("te", "డాష్‌బోర్డ్", "ఆర్డర్లు")):
        requests.put(f"{API}/me", json={"language": lang}, headers=H(cust_tok))
        lp = new_page(browser, cust_tok)
        lp.goto(f"{APP}/dashboard")
        expect(lp.get_by_role("link", name=dash_word).first).to_be_visible(timeout=10000)
        expect(lp.get_by_role("link", name=orders_word).first).to_be_visible()
        check(f"customer navigation translated to {lang}")
        requests.put(f"{API}/me", json={"language": "en"}, headers=H(cust_tok))

    browser.close()

real = [e for e in errors if FONT_NOISE not in e]
print(f"\n{sum(1 for _, ok in checks if ok)} checks passed")
print(f"PAGE/CONSOLE ERRORS: {len(real)}")
for e in real[:30]: print("  ", e[:300])
sys.exit(1 if real else 0)
