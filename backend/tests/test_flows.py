import hmac, hashlib, json, os
from conftest import PW, PNG, make_png
from app import _migrate_legacy_product_statuses


def buy(w, ctok, aid, pid, qty, payment_method="online"):
    assert w.api.put("/api/cart/items", {"product_id": pid, "quantity": qty}, tok=ctok)[0] == 200
    s, r = w.api.post("/api/checkout", {"address_id": aid, "payment_method": payment_method}, tok=ctok)
    return s, r


def test_catalog_requires_login_and_created_products_are_live(w):
    st, _ = w.vendor("seller")
    pid = w.listing(st)
    assert w.api.get("/api/products")[0] == 401
    assert w.api.get(f"/api/products/{pid}")[0] == 401
    c, _ = w.reg("customer")
    s, r = w.api.get("/api/products", tok=c)
    assert s == 200 and [p["id"] for p in r["items"]] == [pid]
    assert "wholesale_price" not in r["items"][0] and r["items"][0]["verified"] is False  # no implied certification
    dealer, _ = w.vendor("dealer")
    bulk = w.api.get("/api/wholesale/products", tok=dealer)
    assert bulk[0] == 200 and [p["id"] for p in bulk[1]["items"]] == [pid]
    assert w.api.post(f"/api/admin/listings/{pid}/approve", tok=w.admin)[0] == 404
    assert w.api.post(f"/api/vendor/products/{pid}/pause", tok=st)[0] == 200
    assert w.api.get(f"/api/products/{pid}", tok=c)[0] == 404


def test_legacy_pending_review_listings_are_published_by_stock(w):
    seller, _ = w.vendor("seller")
    in_stock = w.listing(seller, stock=50)
    no_stock = w.listing(seller, stock=3)
    db = w.app.extensions["db"]
    db.products.update_one({"_id": in_stock}, {"$set": {"status": "pending_review"}})
    db.products.update_one({"_id": no_stock}, {"$set": {"status": "pending_review", "stock": 0}})

    _migrate_legacy_product_statuses(db)

    customer, _ = w.customer()
    dealer, _ = w.vendor("dealer")
    buyer_ids = {p["id"] for p in w.api.get("/api/products", tok=customer)[1]["items"]}
    wholesale_ids = {p["id"] for p in w.api.get("/api/wholesale/products", tok=dealer)[1]["items"]}
    assert in_stock in buyer_ids and in_stock in wholesale_ids
    assert no_stock not in buyer_ids and no_stock not in wholesale_ids
    assert db.products.find_one({"_id": no_stock})["status"] == "out_of_stock"


def test_unapproved_seller_and_dealer_blocked(w):
    t, _ = w.reg("seller")
    assert w.api.post("/api/vendor/products", {"name": "x"}, tok=t)[0] == 403
    d, _ = w.reg("dealer")
    assert w.api.get("/api/wholesale/products", tok=d)[0] == 403


def test_idor_private_products_and_orders(w):
    s1, _ = w.vendor("seller"); s2, _ = w.vendor("seller")
    pid = w.listing(s1)
    assert w.api.get(f"/api/vendor/products/{pid}", tok=s2)[0] == 404
    assert w.api.put(f"/api/vendor/products/{pid}", {"name": "Hacked"}, tok=s2)[0] == 404
    c1, a1 = w.customer(); c2, _ = w.customer()
    _, r = buy(w, c1, a1, pid, 2)
    oid = r["orders"][0]["id"]
    assert w.api.get(f"/api/orders/{oid}", tok=c2)[0] == 404
    assert w.api.get(f"/api/orders/{oid}", tok=s2)[0] == 404
    assert w.api.post(f"/api/orders/{oid}/cancel", tok=c2)[0] == 404
    assert w.api.get(f"/api/orders/{oid}", tok=c1)[0] == 200


def test_customer_cannot_exceed_stock_or_buy_inactive(w):
    st, _ = w.vendor("seller")
    pid = w.listing(st, stock=5)
    c, a = w.customer()
    assert w.api.put("/api/cart/items", {"product_id": pid, "quantity": 6}, tok=c)[0] == 422
    s, r = buy(w, c, a, pid, 5)
    assert s == 201
    # sold out -> hidden from catalogue and cannot be added
    assert w.api.get("/api/products", tok=c)[1]["total"] == 0
    c2, _ = w.customer()
    assert w.api.put("/api/cart/items", {"product_id": pid, "quantity": 1}, tok=c2)[0] == 404
    # paused listing cannot be bought
    pid2 = w.listing(st, stock=5)
    w.api.post(f"/api/vendor/products/{pid2}/pause", tok=st)
    assert w.api.put("/api/cart/items", {"product_id": pid2, "quantity": 1}, tok=c2)[0] == 404


def test_payment_is_server_verified_and_idempotent(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 3)
    oid, ref = r["orders"][0]["id"], r["payment"]["ref"]
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["status"] == "pending_payment"
    # forged webhook rejected
    raw = json.dumps({"ref": ref, "status": "success", "amount": r["payment"]["amount"]}).encode()
    assert w.api.c.post("/api/payments/webhook", data=raw, headers={"X-Signature": "bad", "Content-Type": "application/json"}).status_code == 401
    # wrong amount rejected
    bad = json.dumps({"ref": ref, "status": "success", "amount": 1}).encode()
    sig = hmac.new(b"whsec", bad, hashlib.sha256).hexdigest()
    assert w.api.c.post("/api/payments/webhook", data=bad, headers={"X-Signature": sig, "Content-Type": "application/json"}).status_code == 409
    good_sig = hmac.new(b"whsec", raw, hashlib.sha256).hexdigest()
    for _ in range(2):  # idempotent
        assert w.api.c.post("/api/payments/webhook", data=raw, headers={"X-Signature": good_sig, "Content-Type": "application/json"}).status_code == 200
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["status"] == "confirmed"


def test_unpaid_orders_expire_and_restore_stock(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=10)
    c, a = w.customer()
    buy(w, c, a, pid, 4)
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 6
    w.api.post("/api/system/settings", tok=w.sysadmin)
    assert w.api.put("/api/system/settings", {"unpaid_expiry_minutes": 0}, tok=w.sysadmin)[0] == 200
    assert w.api.post("/api/admin/maintenance/expire-unpaid", tok=w.admin)[1]["cancelled"] == 1
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 10


def test_full_retail_delivery_review(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    c, a = w.customer(); dp, dpid = w.partner()
    _, r = buy(w, c, a, pid, 2)
    oid = r["orders"][0]["id"]
    assert w.pay(c, r["payment"]["ref"])[0] == 200
    # Partners only see ready orders and cannot claim one before seller preparation.
    assert "shipping" in w.api.get(f"/api/orders/{oid}", tok=st)[1]
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["delivery"]["status"] == "unassigned"
    assert not any(o["id"] == oid for o in w.api.get("/api/delivery/jobs?scope=active", tok=dp)[1]["items"])
    assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": "ready_for_pickup"}, tok=st)[0] == 409  # must prepare first
    assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": "preparing"}, tok=st)[0] == 200
    assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": "ready_for_pickup"}, tok=st)[0] == 200
    available = next(o for o in w.api.get("/api/delivery/jobs?scope=active", tok=dp)[1]["items"] if o["id"] == oid)
    assert "name" not in available["shipping"] and "line1" not in available["shipping"]
    dp2, _ = w.partner()
    upd = lambda **k: w.api.post(f"/api/delivery/jobs/{oid}/update", k, tok=dp)
    assert upd(action="pickup")[0] == 404
    code, accepted = upd(action="accept")
    assert code == 200 and accepted["delivery"]["partner_id"] == dpid
    assert accepted["shipping"]["name"] == "Ravi"
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["delivery"]["partner_id"] == dpid
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "accept"}, tok=dp2)[0] == 404
    assert upd(action="pickup")[0] == 200
    assert upd(action="deliver", otp="xxxx")[0] == 409  # completion requires the partner to mark in transit
    assert upd(action="in_transit")[0] == 200
    otp = w.api.get(f"/api/orders/{oid}", tok=c)[1]["delivery_otp"]
    assert upd(action="deliver", otp="xxxx")[0] == 422
    assert upd(action="deliver", otp=otp)[0] == 200
    # another partner cannot touch it
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "accept"}, tok=dp2)[0] == 404
    assert w.api.post(f"/api/products/{pid}/reviews", {"order_id": oid, "rating": 5, "comment": "great"}, tok=c)[0] == 201
    assert w.api.post(f"/api/products/{pid}/reviews", {"order_id": oid, "rating": 5}, tok=c)[0] == 409
    assert w.api.get(f"/api/products/{pid}", tok=c)[1]["rating"] == 5


def test_delivery_partner_application_appears_in_admin_review(w):
    _, partner_id = w.reg("delivery_partner")
    _, legacy_id = w.reg("delivery_partner")
    w.app.extensions["db"].applications.delete_one({"_id": legacy_id})
    dashboard = w.api.get("/api/admin/dashboard", tok=w.admin)[1]
    apps = w.api.get("/api/admin/applications?status=submitted", tok=w.admin)[1]
    assert dashboard["pending_applications"] == 2
    application = next(a for a in apps["items"] if a["id"] == partner_id)
    assert application["role"] == "delivery_partner"
    assert next(a for a in apps["items"] if a["id"] == legacy_id)["legacy"] is True
    code, approved = w.api.post(f"/api/admin/applications/{partner_id}/approve", {}, tok=w.admin)
    assert code == 200 and approved["status"] == "approved"
    code, legacy = w.api.post(f"/api/admin/users/{legacy_id}/approve", tok=w.admin)
    assert code == 200 and legacy["status"] == "active"


def test_retail_cod_offer_acceptance_tracking_and_cash_settlement(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    c, a = w.customer(); dp, _ = w.partner()
    s, r = buy(w, c, a, pid, 2, "cash_on_delivery")
    assert s == 201 and r["payment"] is None
    oid = r["orders"][0]["id"]
    placed = w.api.get(f"/api/orders/{oid}", tok=c)[1]
    assert placed["status"] == "confirmed" and placed["payment"]["status"] == "cod_pending"
    assert placed["delivery"]["status"] == "unassigned"
    assert w.api.get("/api/admin/reports", tok=w.admin)[1]["payments"]["by_status"]["cod_pending"] == 1
    assert not any(o["id"] == oid for o in w.api.get("/api/delivery/jobs?scope=active", tok=dp)[1]["items"])
    for status in ("preparing", "ready_for_pickup"):
        assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": status}, tok=st)[0] == 200
    assert any(o["id"] == oid for o in w.api.get("/api/delivery/jobs?scope=active", tok=dp)[1]["items"])
    update = lambda body: w.api.post(f"/api/delivery/jobs/{oid}/update", body, tok=dp)
    assert update({"action": "accept"})[0] == 200
    assert update({"action": "pickup"})[0] == 200
    track = w.api.post(f"/api/delivery/jobs/{oid}/tracking", {
        "latitude": 17.3851234, "longitude": 78.4867654, "accuracy_m": 12, "eta_minutes": 25,
    }, tok=dp)
    assert track[0] == 200
    buyer_view = w.api.get(f"/api/orders/{oid}", tok=c)[1]
    assert buyer_view["delivery"]["location"]["latitude"] == 17.385123
    assert buyer_view["delivery"]["location"]["longitude"] == 78.486765
    assert buyer_view["delivery"]["eta_at"] and buyer_view["delivery"]["location_updated_at"]
    assert "location" not in w.api.get(f"/api/orders/{oid}", tok=st)[1]["delivery"]
    other, _ = w.customer()
    assert w.api.get(f"/api/orders/{oid}", tok=other)[0] == 404
    otp = buyer_view["delivery_otp"]
    assert update({"action": "in_transit"})[0] == 200
    assert update({"action": "deliver", "otp": otp})[0] == 422
    delivered = update({"action": "deliver", "otp": otp, "cash_collected": True})
    assert delivered[0] == 200 and delivered[1]["payment"]["status"] == "paid"
    assert delivered[1]["delivery"]["location"] is None
    assert w.api.get("/api/admin/dashboard", tok=w.admin)[1]["paid_volume"] == delivered[1]["total"]
    assert w.api.get("/api/admin/reports", tok=w.admin)[1]["payments"]["by_status"]["paid"] == 1


def test_wholesale_cod_requires_partner_cash_confirmation(w):
    st, _ = w.vendor("seller"); dt, _ = w.vendor("dealer"); dp, _ = w.partner()
    pid = w.listing(st, stock=50)
    status, result = w.api.post("/api/wholesale/orders", {
        "product_id": pid, "quantity": 20, "payment_method": "cash_on_delivery",
    }, tok=dt)
    assert status == 201 and result["payment"] is None
    oid = result["order"]["id"]
    placed = w.api.get(f"/api/orders/{oid}", tok=dt)[1]
    assert placed["status"] == "confirmed" and placed["payment"]["status"] == "cod_pending"
    assert placed["delivery"]["status"] == "unassigned"
    for state in ("preparing", "ready_for_pickup"):
        assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": state}, tok=st)[0] == 200
    update = lambda body: w.api.post(f"/api/delivery/jobs/{oid}/update", body, tok=dp)
    assert update({"action": "accept"})[0] == 200
    assert update({"action": "pickup"})[0] == 200
    assert update({"action": "in_transit"})[0] == 200
    proof = w.photo(dp)
    assert update({"action": "deliver", "proof_url": proof})[0] == 422
    delivered = update({"action": "deliver", "proof_url": proof, "cash_collected": True})
    assert delivered[0] == 200 and delivered[1]["payment"]["status"] == "paid"


def test_cancelled_retail_cod_releases_stock_and_payment_state(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=10)
    c, a = w.customer()
    _, result = buy(w, c, a, pid, 2, "cash_on_delivery")
    oid = result["orders"][0]["id"]
    cancelled = w.api.post(f"/api/orders/{oid}/cancel", {"reason": "Changed my mind"}, tok=c)
    assert cancelled[0] == 200 and cancelled[1]["payment"]["status"] == "cancelled"
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 10
    assert w.api.get("/api/admin/dashboard", tok=w.admin)[1]["paid_volume"] == 0
    assert w.api.get("/api/admin/reports", tok=w.admin)[1]["payments"]["by_status"]["cancelled"] == 1


def test_wholesale_moq_stock_inventory_and_resale_limits(w):
    st, sid = w.vendor("seller"); dt, did = w.vendor("dealer"); dp, _ = w.partner()
    pid = w.listing(st, stock=50)
    bulk = lambda q, m="online": w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": q, "payment_method": m}, tok=dt)
    assert bulk(5)[0] == 422 and bulk(51)[0] == 422                    # below MOQ / above stock
    s, r = bulk(20)
    assert s == 201
    oid = r["order"]["id"]
    assert w.pay(dt, r["payment"]["ref"])[0] == 200
    for st_ in ("preparing", "ready_for_pickup"): assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": st_}, tok=st)[0] == 200
    assert w.api.get(f"/api/orders/{oid}", tok=dt)[1]["delivery"]["status"] == "offered"
    for a in ("accept", "pickup"): assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": a}, tok=dp)[0] == 200
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "in_transit"}, tok=dp)[0] == 200
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "deliver"}, tok=dp)[0] == 422  # wholesale needs proof photo
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "deliver", "proof_url": w.photo(dp)}, tok=dp)[0] == 200
    # no resale before receiving
    assert w.api.get("/api/dealer/inventory", tok=dt)[1]["total"] == 0
    assert w.api.post(f"/api/dealer/orders/{oid}/receive", {"received_qty": 18}, tok=dt)[0] == 201  # short delivery
    assert w.api.post(f"/api/dealer/orders/{oid}/receive", {"received_qty": 18}, tok=dt)[0] == 409
    assert w.app.extensions["db"].tickets.count_documents({"type": "dispute", "auto": True}) == 1
    inv = w.api.get("/api/dealer/inventory", tok=dt)[1]["items"][0]
    mk = lambda q: w.api.post("/api/vendor/products", {"inventory_id": inv["id"], "quantity": q, "retail_price": 150}, tok=dt)
    assert mk(19)[0] == 422                                             # above received stock
    s, rp = mk(10)
    assert s == 201 and rp["source"]["order_id"] == oid and rp["origin"]["region"] == "Nallamala"
    assert mk(9)[0] == 422 or mk(8)[0] == 201                           # 18 - 10 = 8 left
    assert w.api.post(f"/api/vendor/products/{rp['id']}/adjust-stock", {"delta": 9}, tok=dt)[0] == 422
    pub = w.api.get(f"/api/products/{rp['id']}", tok=dt)[1]
    assert pub["traceability"]["source_seller"] == "seller biz" and pub["verified"] is False
    # customer buys from dealer
    c, a = w.customer()
    s, r = buy(w, c, a, rp["id"], 3)
    assert s == 201
    # archive returns unsold stock to inventory
    w.api.post(f"/api/vendor/products/{rp['id']}/archive", tok=dt)
    assert w.api.get("/api/dealer/inventory", tok=dt)[1]["items"][0]["available"] >= 7


def test_credit_terms_flow(w):
    st, _ = w.vendor("seller"); dt, did = w.vendor("dealer")
    pid = w.listing(st, stock=30)
    # no credit limit yet: credit terms are refused
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 10, "payment_method": "credit_terms"}, tok=dt)
    assert s == 422 and r["error"]["code"] == "no_credit"
    assert w.api.post(f"/api/admin/users/{did}/credit-limit", {"limit": 100000}, tok=w.admin)[0] == 200
    # within the limit: accepted, seller sets the credit period, due date is recorded
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 10, "payment_method": "credit_terms"}, tok=dt)
    assert s == 201; oid, first_total = r["order"]["id"], r["order"]["total"]
    assert w.api.post(f"/api/vendor/orders/{oid}/credit", {"decision": "accept"}, tok=st)[0] == 422  # credit_days required
    o = w.api.post(f"/api/vendor/orders/{oid}/credit", {"decision": "accept", "credit_days": 14}, tok=st)[1]
    assert o["status"] == "confirmed" and o["payment"]["status"] == "on_credit" and o["payment"]["credit_days"] == 14 and o["payment"]["due_date"]
    # tighten the limit to 1.5x the first order: a second order of the same size is refused before stock is reserved
    limit = round(first_total * 1.5, 2)
    assert w.api.post(f"/api/admin/users/{did}/credit-limit", {"limit": limit}, tok=w.admin)[0] == 200
    stock_before = w.app.extensions["db"].products.find_one({"_id": pid})["stock"]
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 10, "payment_method": "credit_terms"}, tok=dt)
    assert s == 422 and r["error"]["code"] == "credit_limit"
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == stock_before
    # dealer account shows the balance and due date; seller records payment, which settles the balance
    acc = w.api.get("/api/dealer/credit", tok=dt)[1]
    assert acc["limit"] == limit and acc["outstanding"] == first_total and acc["orders"][0]["due_date"]
    assert w.api.post(f"/api/vendor/orders/{oid}/credit-paid", tok=st)[1]["payment"]["status"] == "credit_settled"
    assert w.api.get("/api/dealer/credit", tok=dt)[1]["outstanding"] == 0
    # a settled credit order can no longer be cancelled in-app
    assert w.api.post(f"/api/vendor/orders/{oid}/cancel", {"reason": "x"}, tok=st)[0] == 409

def test_suspension_blocks_operations_and_pauses_listings(w):
    st, sid = w.vendor("seller"); pid = w.listing(st)
    assert w.api.post(f"/api/admin/users/{sid}/status", {"status": "suspended", "reason": "fraud"}, tok=w.admin)[0] == 200
    assert w.api.post("/api/vendor/products", {"name": "xx"}, tok=st)[0] == 403
    c, _ = w.reg("customer")
    assert w.api.get(f"/api/products/{pid}", tok=c)[0] == 404
    assert w.api.post("/api/auth/login", {"email": w.app.extensions["db"].users.find_one({"_id": sid})["email"], "password": PW})[0] == 403


def test_refund_and_audit_trail(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=10)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 2); oid = r["orders"][0]["id"]
    w.pay(c, r["payment"]["ref"])
    assert w.api.post(f"/api/orders/{oid}/cancel", {"reason": "changed mind"}, tok=c)[0] == 200
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["payment"]["status"] == "refund_pending"
    # admin records the request; money is not yet refunded until the provider confirms
    code, o = w.api.post(f"/api/admin/orders/{oid}/refund", {"reason": "buyer cancelled"}, tok=w.admin)
    assert code == 200 and o["payment"]["status"] == "refund_pending"
    rid = o["payment"]["refunds"][0]["id"]
    assert o["payment"]["refunds"][0]["status"] == "requested"
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 10
    # provider confirmation (demo provider) completes it
    assert w.api.post(f"/api/admin/refunds/{rid}/mock-confirm", tok=w.admin)[1]["status"] == "processed"
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["payment"]["status"] == "refunded"
    assert w.api.post(f"/api/admin/refunds/{rid}/mock-confirm", tok=w.admin)[1]["status"] == "processed"  # idempotent
    actions = {x["action"] for x in w.api.get("/api/system/audit?per_page=50", tok=w.sysadmin)[1]["items"]}
    assert {"order.create", "order.confirmed", "order.cancelled", "payment.paid", "payment.refund_requested", "payment.refunded", "product.create", "application.approved"} <= actions
    assert w.api.get("/api/system/audit", tok=w.admin)[0] == 403
    assert w.api.get("/api/system/audit", tok=c)[0] == 403

def test_listing_verification_needs_evidence_and_edits_stay_live(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    assert w.api.post(f"/api/admin/listings/{pid}/verification", {"status": "verified"}, tok=w.admin)[0] == 422
    s, p = w.api.post(f"/api/admin/listings/{pid}/verification", {"status": "verified", "evidence": [{"type": "forest_dept_permit", "reference": "FD/2026/118"}]}, tok=w.admin)
    assert s == 200 and w.api.get(f"/api/products/{pid}", tok=st)[1]["verified"] is True
    assert w.api.put(f"/api/vendor/products/{pid}", {"name": "Renamed honey"}, tok=st)[1]["status"] == "active"
    assert w.api.get("/api/products", tok=st)[1]["total"] == 1


def test_role_gates(w):
    c, _ = w.customer(); st, _ = w.vendor("seller")
    assert w.api.get("/api/admin/users", tok=c)[0] == 403
    assert w.api.get("/api/admin/users")[0] == 401
    assert w.api.post("/api/system/admins", {"name": "n", "email": "a@b.co", "password": PW, "phone": "9876543210"}, tok=w.admin)[0] == 403
    s, r = w.api.post("/api/system/admins", {"name": "New Admin", "email": "na@b.co", "password": PW, "phone": "9876543210"}, tok=w.sysadmin)
    assert s == 201 and r["role"] == "admin"
    assert w.api.get("/api/cart", tok=st)[0] == 403
    # admin cannot suspend another admin; system admin can
    assert w.api.post(f"/api/admin/users/{r['id']}/status", {"status": "suspended", "reason": "x"}, tok=w.admin)[0] == 403
    assert w.api.post(f"/api/admin/users/{r['id']}/status", {"status": "suspended", "reason": "x"}, tok=w.sysadmin)[0] == 200


# =====================================================================================
# Part 2: marketplace, seller catalogue and dealer wholesale
# =====================================================================================
import io


def upload(w, tok, data, name="a.png"):
    return w.api.req("post", "/api/uploads/image", tok=tok, data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")


def fulfil(w, oid, vtok, buyer, dp, dpid, retail=True):
    """Seller prepares -> a partner accepts the order and delivers with code/proof."""
    api = w.api
    for st_ in ("preparing", "ready_for_pickup"): assert api.post(f"/api/vendor/orders/{oid}/status", {"status": st_}, tok=vtok)[0] == 200
    order = api.get(f"/api/orders/{oid}", tok=buyer)[1]
    if not order["delivery"]["partner_id"]:
        assert api.post(f"/api/admin/orders/{oid}/assign", {"partner_id": dpid}, tok=w.admin)[0] == 200
    for a in ("accept", "pickup", "in_transit"): assert api.post(f"/api/delivery/jobs/{oid}/update", {"action": a}, tok=dp)[0] == 200
    body = {"action": "deliver", **({"otp": api.get(f"/api/orders/{oid}", tok=buyer)[1]["delivery_otp"]} if retail else {"proof_url": w.photo(dp)})}
    assert api.post(f"/api/delivery/jobs/{oid}/update", body, tok=dp)[0] == 200


def bulk_received(w, st, dt, dp, dpid, pid, qty, received=None, **recv):
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": qty, "payment_method": "online"}, tok=dt)
    assert s == 201, r
    oid = r["order"]["id"]
    assert w.pay(dt, r["payment"]["ref"])[0] == 200
    fulfil(w, oid, st, dt, dp, dpid, retail=False)
    s, rr = w.api.post(f"/api/dealer/orders/{oid}/receive", {"received_qty": qty if received is None else received, **recv}, tok=dt)
    assert s == 201, rr
    return oid, rr["inventory"]


def resale(w, dt, inv_id, qty, price=150):
    s, rp = w.api.post("/api/vendor/products", {"inventory_id": inv_id, "quantity": qty, "retail_price": price}, tok=dt)
    assert s == 201, rp
    assert rp["status"] == "active"
    return rp["id"]


def test_seller_listing_fields_photos_and_units(w):
    st, _ = w.vendor("seller"); other, _ = w.vendor("seller")
    base = {"name": "Wild honey", "category": "honey", "unit": "ml", "retail_price": 350, "stock": 10, "origin": {"region": "Nallamala"}}
    s, p = w.api.post("/api/vendor/products", {**base, "unit": "ml"}, tok=st)
    assert s == 201 and p["status"] == "active" and p["currency"] == "INR" and p["photos"] == []
    assert w.api.post("/api/vendor/products", {**base, "unit": "pack"}, tok=st)[0] == 201
    assert w.api.post("/api/vendor/products", {**base, "unit": "tonne"}, tok=st)[0] == 422          # unknown unit
    assert w.api.post("/api/vendor/products", {**base, "retail_price": -5}, tok=st)[0] == 422         # non-negative price
    assert w.api.post("/api/vendor/products", {**base, "stock": -1}, tok=st)[0] == 422
    assert w.api.post(f"/api/vendor/products/{p['id']}/submit", tok=st)[0] == 409                    # already published
    # another seller's uploaded photo cannot be attached
    assert w.api.post("/api/vendor/products", {**base, "photos": [w.photo(other)]}, tok=st)[0] == 422
    mine = w.photo(st)
    assert w.api.post("/api/vendor/products", {**base, "photos": [mine, mine]}, tok=st)[0] == 422    # duplicates refused
    a, b = w.photo(st), w.photo(st)
    s, p = w.api.post("/api/vendor/products", {**base, "photos": [a, b]}, tok=st)
    assert s == 201 and p["photos"][0] == a                                                          # first photo is the cover
    s, p = w.api.put(f"/api/vendor/products/{p['id']}", {"photos": [b, a]}, tok=st)
    assert s == 200 and p["photos"][0] == b                                                          # cover can be changed


def test_dealer_resale_uses_source_photos_and_cannot_upload_product_photos(w):
    st, _ = w.vendor("seller"); dt, _ = w.vendor("dealer"); dp, dpid = w.partner()
    pid = w.listing(st, stock=50)
    _, inv = bulk_received(w, st, dt, dp, dpid, pid, 10)
    photo = w.photo(dt)
    payload = {"inventory_id": inv["id"], "quantity": 3, "retail_price": 150, "photos": [photo]}
    assert w.api.post("/api/vendor/products", payload, tok=dt)[0] == 403
    created = w.api.post("/api/vendor/products", {k: v for k, v in payload.items() if k != "photos"}, tok=dt)
    assert created[0] == 201
    assert created[1]["photos"] == w.app.extensions["db"].products.find_one({"_id": pid})["photos"]
    assert w.api.put(f"/api/vendor/products/{created[1]['id']}", {"photos": [photo]}, tok=dt)[0] == 403


def test_nearest_partner_offer_is_private_and_location_is_not_public(w):
    st, _ = w.vendor("seller"); near, _ = w.partner(); far, _ = w.partner()
    pid = w.listing(st)
    c, _ = w.customer()
    s, address = w.api.post("/api/me/addresses", {"name": "Ravi", "phone": "9876543210", "line1": "12 MG Road",
        "district": "Hyderabad", "state": "Telangana", "pincode": "500001",
        "location": {"latitude": 17.385, "longitude": 78.486}}, tok=c)
    assert s == 201
    _, order = buy(w, c, address["id"], pid, 1)
    oid = order["orders"][0]["id"]
    assert w.pay(c, order["payment"]["ref"])[0] == 200
    assert w.api.post("/api/delivery/location", {"latitude": 17.386, "longitude": 78.487, "district": "Other"}, tok=near)[0] == 200
    assert w.api.post("/api/delivery/location", {"latitude": 18.0, "longitude": 79.0, "district": "Hyderabad"}, tok=far)[0] == 200
    assert w.api.post("/api/delivery/location", {"latitude": 95, "longitude": 79}, tok=far)[0] == 422
    assert "delivery_location" not in w.api.get("/api/me", tok=near)[1]
    for state in ("preparing", "ready_for_pickup"):
        assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": state}, tok=st)[0] == 200
    buyer_view = w.api.get(f"/api/orders/{oid}", tok=c)[1]
    assert buyer_view["delivery"]["status"] == "offered" and buyer_view["delivery"]["expected_delivery_at"]
    near_jobs = w.api.get("/api/delivery/jobs?scope=active", tok=near)[1]["items"]
    far_jobs = w.api.get("/api/delivery/jobs?scope=active", tok=far)[1]["items"]
    assert any(o["id"] == oid for o in near_jobs)
    assert not any(o["id"] == oid for o in far_jobs)
    offered = next(o for o in near_jobs if o["id"] == oid)
    assert "line1" not in offered["shipping"] and "latitude" not in offered["shipping"]
    assert w.api.req("delete", "/api/delivery/location", tok=far)[0] == 200
    assert w.api.post("/api/delivery/location", {"district": "Hyderabad"}, tok=far)[1]["sharing"] is False
    c2, a2 = w.customer()
    _, order2 = buy(w, c2, a2, pid, 1)
    oid2 = order2["orders"][0]["id"]
    assert w.pay(c2, order2["payment"]["ref"])[0] == 200
    for state in ("preparing", "ready_for_pickup"):
        assert w.api.post(f"/api/vendor/orders/{oid2}/status", {"status": state}, tok=st)[0] == 200
    assert any(o["id"] == oid2 for o in w.api.get("/api/delivery/jobs?scope=active", tok=far)[1]["items"])
    assert w.api.req("delete", "/api/delivery/location", tok=near)[0] == 200


def test_order_chat_is_limited_to_buyer_and_seller(w):
    st, _ = w.vendor("seller"); other_seller, _ = w.vendor("seller")
    pid = w.listing(st)
    buyer, address = w.customer(); other_buyer, _ = w.customer()
    _, order = buy(w, buyer, address, pid, 1)
    oid = order["orders"][0]["id"]
    sent = w.api.post(f"/api/orders/{oid}/messages", {"message": "Please confirm the harvest details."}, tok=buyer)
    assert sent[0] == 201
    assert w.api.get(f"/api/orders/{oid}/messages", tok=st)[1]["items"][0]["message"] == sent[1]["message"]
    assert any("sent you a message" in n["body"] for n in w.api.get("/api/notifications", tok=st)[1]["items"])
    reply = w.api.post(f"/api/orders/{oid}/messages", {"message": "Yes, I can confirm the harvest details."}, tok=st)
    assert reply[0] == 201
    buyer_messages = w.api.get(f"/api/orders/{oid}/messages", tok=buyer)[1]["items"]
    assert buyer_messages[0]["sender_id"] == reply[1]["sender_id"] and buyer_messages[0]["message"] == reply[1]["message"]
    assert any("sent you a message" in n["body"] for n in w.api.get("/api/notifications", tok=buyer)[1]["items"])
    assert w.api.get(f"/api/orders/{oid}/messages", tok=other_buyer)[0] == 404
    assert w.api.post(f"/api/orders/{oid}/messages", {"message": "intrusion"}, tok=other_seller)[0] == 404
    assert w.api.get(f"/api/orders/{oid}/messages", tok=w.admin)[0] == 403


def test_seven_day_return_requires_seller_review_and_supports_cod(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=10)
    buyer, address = w.customer(); dp, _ = w.partner()
    _, order = buy(w, buyer, address, pid, 2, "cash_on_delivery")
    oid = order["orders"][0]["id"]
    for state in ("preparing", "ready_for_pickup"):
        assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": state}, tok=st)[0] == 200
    for action in ("accept", "pickup", "in_transit"):
        assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": action}, tok=dp)[0] == 200
    otp = w.api.get(f"/api/orders/{oid}", tok=buyer)[1]["delivery_otp"]
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "deliver", "otp": otp, "cash_collected": True}, tok=dp)[0] == 200
    assert w.api.post(f"/api/orders/{oid}/returns", {"reason": "The product was damaged."}, tok=buyer)[0] == 201
    assert w.api.post(f"/api/orders/{oid}/returns", {"reason": "Duplicate request"}, tok=buyer)[0] == 409
    assert w.api.post(f"/api/vendor/orders/{oid}/return", {"decision": "approve"}, tok=st)[0] == 200
    assert w.api.get(f"/api/orders/{oid}", tok=buyer)[1]["return_request"]["status"] == "approved"
    received = w.api.post(f"/api/vendor/orders/{oid}/return/receive", tok=st)
    assert received[0] == 200 and received[1]["status"] == "returned"
    assert received[1]["return_request"]["status"] == "received_support_required"
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 10
    assert w.app.extensions["db"].tickets.count_documents({"order_id": oid, "type": "support"}) == 1
    assert w.api.get(f"/api/orders/{oid}", tok=buyer)[1]["delivery"]["partner_phone"]


def test_return_window_closes_after_seven_days(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    buyer, address = w.customer()
    _, order = buy(w, buyer, address, pid, 1)
    oid = order["orders"][0]["id"]
    w.app.extensions["db"].orders.update_one({"_id": oid}, {"$set": {"status": "delivered", "delivery.status": "delivered",
        "delivery.delivered_at": "2020-01-01T00:00:00.000000Z"}})
    assert w.api.post(f"/api/orders/{oid}/returns", {"reason": "Too late"}, tok=buyer)[0] == 409


def test_online_return_refund_waits_for_provider_confirmation(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=5)
    buyer, address = w.customer(); dp, dpid = w.partner()
    _, order = buy(w, buyer, address, pid, 1)
    oid = order["orders"][0]["id"]
    assert w.pay(buyer, order["payment"]["ref"])[0] == 200
    fulfil(w, oid, st, buyer, dp, dpid)
    assert w.api.post(f"/api/orders/{oid}/returns", {"reason": "Item was not as expected."}, tok=buyer)[0] == 201
    assert w.api.post(f"/api/vendor/orders/{oid}/return", {"decision": "approve"}, tok=st)[0] == 200
    returned = w.api.post(f"/api/vendor/orders/{oid}/return/receive", tok=st)
    assert returned[0] == 200 and returned[1]["payment"]["status"] == "refund_pending"
    refund_id = returned[1]["return_request"]["refund_id"]
    assert w.api.get(f"/api/orders/{oid}", tok=buyer)[1]["payment"]["status"] == "refund_pending"
    assert w.api.post(f"/api/admin/refunds/{refund_id}/mock-confirm", tok=w.admin)[1]["status"] == "processed"
    assert w.api.get(f"/api/orders/{oid}", tok=buyer)[1]["payment"]["status"] == "refunded"


def test_wholesale_listing_requires_price_moq_and_valid_tiers(w):
    st, _ = w.vendor("seller")
    base = {"name": "Wild honey", "category": "honey", "unit": "kg", "retail_price": 100, "stock": 100}
    assert w.api.post("/api/vendor/products", {**base, "wholesale_enabled": True, "moq": 10}, tok=st)[0] == 422              # no wholesale price
    assert w.api.post("/api/vendor/products", {**base, "wholesale_enabled": True, "wholesale_price": 70}, tok=st)[0] == 422  # no MOQ
    assert w.api.post("/api/vendor/products", {**base, "wholesale_enabled": True, "wholesale_price": 70, "moq": 0}, tok=st)[0] == 422
    assert w.api.post("/api/vendor/products", {**base, "wholesale_enabled": True, "wholesale_price": 120, "moq": 10}, tok=st)[0] == 422  # above retail
    ok = {**base, "wholesale_enabled": True, "wholesale_price": 70, "moq": 10}
    assert w.api.post("/api/vendor/products", {**ok, "price_tiers": [{"min_qty": 30, "price": 75}]}, tok=st)[0] == 422      # tier must be cheaper
    assert w.api.post("/api/vendor/products", {**ok, "price_tiers": [{"min_qty": 5, "price": 60}]}, tok=st)[0] == 422       # tier below MOQ
    s, p = w.api.post("/api/vendor/products", {**ok, "price_tiers": [{"min_qty": 30, "price": 65}, {"min_qty": 50, "price": 60}]}, tok=st)
    assert s == 201 and len(p["price_tiers"]) == 2
    s, p = w.api.put(f"/api/vendor/products/{p['id']}", {"wholesale_enabled": False}, tok=st)
    assert s == 200 and p["wholesale_price"] is None and p["moq"] is None and p["price_tiers"] == []


def test_wholesale_feed_requires_seller_pricing_and_50_units_in_stock(w):
    seller, _ = w.vendor("seller")
    dealer, _ = w.vendor("dealer")
    visible = w.listing(seller, stock=50)
    below_threshold = w.listing(seller, stock=49)
    plain_retail = w.listing(seller, stock=100, wholesale=False)
    grams_below_threshold = w.listing(seller, stock=49999, unit="g")
    grams_at_threshold = w.listing(seller, stock=50000, unit="g")

    products = w.api.get("/api/wholesale/products", tok=dealer)[1]["items"]
    dealer_ids = {p["id"] for p in products}
    assert visible in dealer_ids and grams_at_threshold in dealer_ids
    assert below_threshold not in dealer_ids and plain_retail not in dealer_ids
    assert grams_below_threshold not in dealer_ids
    buyer_ids = {p["id"] for p in w.api.get("/api/products", tok=dealer)[1]["items"]}
    assert {visible, below_threshold, plain_retail, grams_below_threshold, grams_at_threshold} <= buyer_ids


def test_price_tier_quote_and_order_snapshot(w):
    st, _ = w.vendor("seller"); dt, did = w.vendor("dealer")
    assert w.api.post(f"/api/admin/users/{did}/credit-limit", {"limit": 1000000}, tok=w.admin)[0] == 200
    pid = w.listing(st, stock=100, price_tiers=[{"min_qty": 30, "price": 65}, {"min_qty": 50, "price": 60}])
    quote = lambda q: w.api.get(f"/api/wholesale/quote?product_id={pid}&quantity={q}", tok=dt)
    assert quote(10)[1]["unit_price"] == 70 and quote(35)[1]["unit_price"] == 65 and quote(50)[1]["unit_price"] == 60
    assert quote(9)[0] == 422 and quote(101)[0] == 422
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 35, "payment_method": "credit_terms"}, tok=dt)
    assert s == 201
    o = w.api.get(f"/api/orders/{r['order']['id']}", tok=dt)[1]
    assert o["items"][0]["unit_price"] == 65 and o["moq_applied"] == 10 and o["price_tier"]["min_qty"] == 30 and o["subtotal"] == 2275
    # the seller changes the listing later; the order keeps its agreed price
    assert w.api.put(f"/api/vendor/products/{pid}", {"wholesale_price": 50, "price_tiers": []}, tok=st)[0] == 200
    assert w.api.get(f"/api/orders/{r['order']['id']}", tok=dt)[1]["items"][0]["unit_price"] == 65


def test_wholesale_tax_shipping_total_and_address(w):
    st, _ = w.vendor("seller"); dt, _ = w.vendor("dealer")
    pid = w.listing(st, stock=100)
    assert w.api.put("/api/system/settings", {"wholesale_tax_percent": 5, "wholesale_shipping_fee": 100}, tok=w.sysadmin)[0] == 200
    q = w.api.get(f"/api/wholesale/quote?product_id={pid}&quantity=20", tok=dt)[1]
    assert (q["subtotal"], q["tax"], q["shipping"], q["total"]) == (1400, 70, 100, 1570)
    s, a = w.api.post("/api/me/addresses", {"name": "Godown", "phone": "9876543210", "line1": "Plot 5 Warehouse Rd", "district": "Hyderabad", "state": "Telangana", "pincode": "500002"}, tok=dt)
    assert s == 201
    assert w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 20, "payment_method": "online", "address_id": "nope"}, tok=dt)[0] == 422
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 20, "payment_method": "online", "address_id": a["id"]}, tok=dt)
    assert s == 201 and r["order"]["total"] == 1570 and r["payment"]["amount"] == 1570
    o = w.api.get(f"/api/orders/{r['order']['id']}", tok=dt)[1]
    assert (o["subtotal"], o["tax"], o["delivery_fee"], o["total"]) == (1400, 70, 100, 1570) and o["shipping"]["line1"] == "Plot 5 Warehouse Rd"
    # no address chosen -> the approved business address is used
    s, r2 = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 20, "payment_method": "online"}, tok=dt)
    assert w.api.get(f"/api/orders/{r2['order']['id']}", tok=dt)[1]["shipping"]["line1"] == "Main road"


def test_seller_stock_ledger(w):
    st, _ = w.vendor("seller"); other, _ = w.vendor("seller"); dt, _ = w.vendor("dealer")
    pid = w.listing(st, stock=100)
    moves = lambda **p: w.api.get("/api/vendor/stock-movements?per_page=50" + "".join(f"&{k}={v}" for k, v in p.items()), tok=st)[1]["items"]
    assert [(m["type"], m["qty"], m["balance_after"]) for m in moves(product_id=pid)] == [("opening", 100, 100)]
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 3); oid = r["orders"][0]["id"]
    assert moves(type="sale")[0]["qty"] == -3 and moves(type="sale")[0]["balance_after"] == 97
    assert w.api.post(f"/api/orders/{oid}/cancel", {"reason": "changed mind"}, tok=c)[0] == 200
    assert moves(type="return")[0]["qty"] == 3 and moves(type="return")[0]["balance_after"] == 100
    assert w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 20, "payment_method": "online"}, tok=dt)[0] == 201
    assert moves(type="dealer_bulk_sale")[0]["qty"] == -20
    assert w.api.post(f"/api/vendor/products/{pid}/adjust-stock", {"delta": -2, "kind": "damaged"}, tok=st)[0] == 422    # reason required
    assert w.api.post(f"/api/vendor/products/{pid}/adjust-stock", {"delta": -2, "kind": "damaged", "reason": "Spoiled in storage"}, tok=st)[0] == 200
    assert w.api.post(f"/api/vendor/products/{pid}/adjust-stock", {"delta": 5, "reason": "Recount"}, tok=st)[0] == 200
    assert {m["type"] for m in moves()} >= {"opening", "sale", "return", "dealer_bulk_sale", "damaged", "adjustment"}
    assert w.api.get("/api/vendor/stock-movements", tok=other)[1]["total"] == 0          # ledgers are private to their owner
    assert w.api.get("/api/vendor/stock-movements", tok=c)[0] == 403


def test_dealer_inventory_ledger_damage_return_and_stock_isolation(w):
    st, _ = w.vendor("seller"); dt, _ = w.vendor("dealer"); dp, dpid = w.partner()
    pid = w.listing(st, stock=50)
    oid, inv = bulk_received(w, st, dt, dp, dpid, pid, 20, proof_url=w.photo(dt))
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 30
    led = lambda **p: w.api.get("/api/vendor/stock-movements?per_page=50" + "".join(f"&{k}={v}" for k, v in p.items()), tok=dt)[1]["items"]
    assert led(type="received")[0]["qty"] == 20 and led(type="received")[0]["evidence_url"]
    rid = resale(w, dt, inv["id"], 10)
    assert {m["type"] for m in led(inventory_id=inv["id"])} >= {"received", "listed", "opening"}
    # damaged goods: reason and photo evidence required, and stock never goes below zero
    adj = lambda **b: w.api.post(f"/api/dealer/inventory/{inv['id']}/adjust", b, tok=dt)
    assert adj(kind="damaged", quantity=3, reason="Leaking pack")[0] == 422                       # no evidence
    assert adj(kind="damaged", quantity=3, reason="x", evidence_url=w.photo(dt))[0] == 422        # reason too short
    assert adj(kind="damaged", quantity=3, reason="Leaking pack", evidence_url=w.photo(st))[0] == 422  # someone else's photo
    s, v = adj(kind="damaged", quantity=3, reason="Leaking pack", evidence_url=w.photo(dt))
    assert s == 200 and v["available"] == 7 and v["damaged"] == 3 and v["listed"] == 10
    assert adj(kind="damaged", quantity=8, reason="Too many units", evidence_url=w.photo(dt))[0] == 422
    assert adj(kind="adjustment", quantity=2, reason="Counting loss")[1]["available"] == 5
    assert adj(kind="return", quantity=1, reason="Customer return", evidence_url=w.photo(dt))[0] == 422   # nothing delivered yet
    assert {"damaged", "adjustment"} <= {m["type"] for m in led(inventory_id=inv["id"])}
    # a customer buys from the dealer: dealer stock drops, the source seller's stock is untouched
    c, a = w.customer()
    s, r = buy(w, c, a, rid, 4); coid = r["orders"][0]["id"]
    assert s == 201 and w.api.get("/api/dealer/inventory", tok=dt)[1]["items"][0]["reserved"] == 4
    assert w.pay(c, r["payment"]["ref"])[0] == 200
    assert w.app.extensions["db"].products.find_one({"_id": rid})["stock"] == 6
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 30
    fulfil(w, coid, dt, c, dp, dpid)
    v = w.api.get("/api/dealer/inventory", tok=dt)[1]["items"][0]
    assert v["sold"] == 4 and v["reserved"] == 0 and v["returnable"] == 4
    assert adj(kind="return", quantity=5, reason="Customer return", evidence_url=w.photo(dt))[0] == 422   # more than was delivered
    s, v = adj(kind="return", quantity=2, reason="Customer return", evidence_url=w.photo(dt))
    assert s == 200 and v["returned"] == 2 and v["sold"] == 2 and v["available"] == 7
    # another dealer cannot touch this lot
    d2, _ = w.vendor("dealer")
    assert w.api.post(f"/api/dealer/inventory/{inv['id']}/adjust", {"kind": "adjustment", "quantity": 1, "reason": "steal"}, tok=d2)[0] == 404


def test_damaged_resale_stock_needs_dealer_evidence(w):
    st, _ = w.vendor("seller"); dt, _ = w.vendor("dealer"); dp, dpid = w.partner()
    pid = w.listing(st, stock=50)
    _, inv = bulk_received(w, st, dt, dp, dpid, pid, 20)
    rid = resale(w, dt, inv["id"], 10)
    dmg = lambda **b: w.api.post(f"/api/vendor/products/{rid}/adjust-stock", {"delta": -2, "kind": "damaged", "reason": "Broken seal", **b}, tok=dt)
    assert dmg()[0] == 422
    assert dmg(evidence_url=w.photo(dt))[0] == 200
    v = w.api.get("/api/dealer/inventory", tok=dt)[1]["items"][0]
    assert v["damaged"] == 2 and v["listed"] == 8 and v["available"] == 10   # written off, not returned to the unlisted pool


def test_receipt_proof_and_discrepancy(w):
    st, _ = w.vendor("seller"); dt, _ = w.vendor("dealer"); dp, dpid = w.partner()
    pid = w.listing(st, stock=50)
    s, r = w.api.post("/api/wholesale/orders", {"product_id": pid, "quantity": 20, "payment_method": "online"}, tok=dt)
    oid = r["order"]["id"]; w.pay(dt, r["payment"]["ref"]); fulfil(w, oid, st, dt, dp, dpid, retail=False)
    assert w.api.post(f"/api/dealer/orders/{oid}/receive", {"received_qty": 15, "proof_url": w.photo(st)}, tok=dt)[0] == 422   # not the dealer's photo
    proof = w.photo(dt)
    assert w.api.post(f"/api/dealer/orders/{oid}/receive", {"received_qty": 15, "proof_url": proof, "note": "5 kg short"}, tok=dt)[0] == 201
    rec = w.api.get(f"/api/orders/{oid}", tok=dt)[1]["received"]
    assert rec["qty"] == 15 and rec["ordered"] == 20 and rec["short"] is True and rec["proof_url"] == proof
    assert w.app.extensions["db"].tickets.count_documents({"type": "dispute", "auto": True}) == 1


def test_image_upload_rules(w):
    st, _ = w.vendor("seller")
    assert upload(w, st, make_png(200, 150))[0] == 201
    assert upload(w, st, b"GIF89a" + b"0" * 200, "a.png")[0] == 415                       # content decides, not the filename
    assert upload(w, st, b"not an image at all", "a.jpg")[0] == 415
    assert upload(w, st, make_png(50, 50))[0] == 422                                       # too small
    assert upload(w, st, make_png(9000, 100))[0] == 422                                    # too large
    assert w.api.req("post", "/api/uploads/image", tok=st, data={}, content_type="multipart/form-data")[0] == 422
    assert w.api.req("post", "/api/uploads/image", data={"file": (io.BytesIO(PNG), "a.png")}, content_type="multipart/form-data")[0] == 401



def test_cloudinary_signed_upload_and_registration(w):
    st, sid = w.vendor("seller"); other, oid_ = w.vendor("seller")
    assert w.api.post("/api/uploads/sign", tok=st)[0] == 501                              # not configured: local upload is used
    w.app.config.update(CLOUDINARY_CLOUD_NAME="demo", CLOUDINARY_API_KEY="key123", CLOUDINARY_API_SECRET="topsecret")
    s, sig = w.api.post("/api/uploads/sign", tok=st)
    assert s == 200 and sig["folder"] == f"vandhan/{sid}" and "topsecret" not in str(sig)
    assert sig["signature"] == hashlib.sha1(f"allowed_formats=jpg,png,webp&folder={sig['folder']}&timestamp={sig['timestamp']}topsecret".encode()).hexdigest()
    assert w.api.post("/api/uploads/sign")[0] == 401
    pub = f"vandhan/{sid}/honey1"
    good = {"public_id": pub, "version": 1700000000, "secure_url": f"https://res.cloudinary.com/demo/image/upload/v1700000000/{pub}.jpg", "format": "jpg", "bytes": 1234,
            "signature": hashlib.sha1(f"public_id={pub}&version=1700000000topsecret".encode()).hexdigest()}
    assert w.api.post("/api/uploads/image/register", {**good, "signature": "0" * 40}, tok=st)[0] == 422            # forged signature
    assert w.api.post("/api/uploads/image/register", good, tok=other)[0] == 422                                      # someone else's folder
    assert w.api.post("/api/uploads/image/register", {**good, "secure_url": "https://evil.example/x.jpg"}, tok=st)[0] == 422
    s, r = w.api.post("/api/uploads/image/register", good, tok=st)
    assert s == 201 and r["url"] == good["secure_url"]
    body = {"name": "Wild honey", "category": "honey", "unit": "kg", "retail_price": 100, "stock": 5, "photos": [r["url"]]}
    assert w.api.post("/api/vendor/products", body, tok=st)[0] == 201                                                # accepted as a product photo
    assert w.api.post("/api/vendor/products", body, tok=other)[0] == 422                                             # but only for its owner


def test_orphan_image_purge_keeps_images_in_use(w):
    from app.core import ago
    st, _ = w.vendor("seller")
    pid = w.listing(st)
    unused = upload(w, st, make_png())[1]
    db = w.app.extensions["db"]
    assert os.path.exists(os.path.join(w.app.config["UPLOAD_DIR"], "public", unused["url"].rsplit("/", 1)[1]))
    db.files.update_many({}, {"$set": {"created_at": ago(days=40)}})
    used = db.products.find_one({"_id": pid})["photos"][0]
    s, r = w.api.post("/api/admin/maintenance/purge-orphan-images", tok=w.admin)
    assert s == 200 and r["removed"] == 1
    assert db.files.find_one({"_id": unused["id"]}) is None and not os.path.exists(os.path.join(w.app.config["UPLOAD_DIR"], "public", unused["url"].rsplit("/", 1)[1]))
    assert db.files.find_one({"_id": used.split("/")[-1].split(".")[0]}) is not None
    assert w.api.post("/api/admin/maintenance/purge-orphan-images", tok=st)[0] == 403
    # recent uploads are kept even when unused
    fresh = upload(w, st, make_png())[1]
    assert w.api.post("/api/admin/maintenance/purge-orphan-images", tok=w.admin)[1]["removed"] == 0 and db.files.find_one({"_id": fresh["id"]})


def test_role_upgrade_needs_approval_and_never_adds_a_second_role(w):
    c, _ = w.reg("customer")
    s, r = w.api.post("/api/me/role-upgrade", {"role": "dealer"}, tok=c)
    assert s == 200 and r["role"] == "dealer" and r["status"] == "pending_verification" and r["approved"] is False
    assert w.api.get("/api/wholesale/products", tok=c)[0] == 403                          # still blocked until an admin approves
    assert w.api.post("/api/me/role-upgrade", {"role": "seller"}, tok=c)[0] == 403        # dealers cannot also become sellers
    prof = {"business_name": "Upgrade Traders", "contact_phone": "9876543210", "service_area": "Telangana and Andhra",
            "address": {"line1": "Main road", "district": "Adilabad", "state": "Telangana", "pincode": "504001"}, "id_proof_type": "aadhaar", "id_proof_number": "1234 5678 9012"}
    assert w.api.put("/api/applications/me", prof, tok=c)[0] == 200 and w.api.post("/api/applications/me/submit", tok=c)[0] == 200
    uid_ = w.app.extensions["db"].users.find_one({"role": "dealer"})["_id"]
    assert w.api.post(f"/api/admin/applications/{uid_}/approve", {}, tok=w.admin)[0] == 200
    assert w.api.get("/api/wholesale/products", tok=c)[0] == 200
    # sellers, and customers with an open order, cannot switch
    st, _ = w.vendor("seller")
    assert w.api.post("/api/me/role-upgrade", {"role": "dealer"}, tok=st)[0] == 403
    pid = w.listing(st); c2, a2 = w.customer(); buy(w, c2, a2, pid, 1)
    assert w.api.post("/api/me/role-upgrade", {"role": "seller"}, tok=c2)[0] == 409
    assert w.api.post("/api/me/role-upgrade", {"role": "admin"}, tok=c2)[0] == 422


def test_marketplace_filters_labels_and_stock_levels(w):
    st, sid = w.vendor("seller"); dt, did = w.vendor("dealer"); dp, dpid = w.partner()
    w.app.extensions["db"].applications.update_one({"_id": sid}, {"$set": {"profile.service_area": "Telangana"}})
    pid = w.listing(st, stock=50)
    _, inv = bulk_received(w, st, dt, dp, dpid, pid, 20)
    rid = resale(w, dt, inv["id"], 3)
    c, a = w.customer()
    items = lambda qs="": w.api.get("/api/products?per_page=50" + qs, tok=c)[1]["items"]
    assert {p["id"] for p in items()} == {pid, rid}
    assert [p["id"] for p in items("&seller_type=dealer")] == [rid] and [p["id"] for p in items("&seller_type=seller")] == [pid]
    by = {p["id"]: p for p in items()}
    assert by[pid]["vendor"]["role"] == "seller" and by[rid]["vendor"]["role"] == "dealer"
    assert by[pid]["vendor"]["service_area"] == "Telangana" and by[pid]["stock_level"] == "in_stock" and by[rid]["stock_level"] == "low"
    assert by[pid]["currency"] == "INR" and "wholesale_price" not in by[pid]
    # sell out the dealer listing: hidden by default, shown (as out of stock) when availability=all
    buy(w, c, a, rid, 3)
    assert [p["id"] for p in items()] == [pid]
    allp = {p["id"]: p for p in items("&availability=all")}
    assert allp[rid]["status"] == "out_of_stock" and allp[rid]["stock_level"] == "out"
    assert [p["id"] for p in items("&min_price=100&max_price=120")] == [pid] and items("&min_price=500") == []


def test_admin_moderation_shows_seller_and_history(w):
    st, _ = w.vendor("seller")
    pid = w.listing(st)
    row = w.api.get("/api/admin/listings?status=active", tok=w.admin)[1]["items"][0]
    assert row["vendor"]["name"] == "seller biz" and row["vendor"]["role"] == "seller" and row["photos"]
    s, h = w.api.get(f"/api/admin/listings/{pid}/history", tok=w.admin)
    assert s == 200 and h["items"][0]["action"] == "product.create"
    w.api.post(f"/api/admin/listings/{pid}/pause", {"reason": "Blurry photo"}, tok=w.admin)
    assert [x["note"] for x in w.api.get(f"/api/admin/listings/{pid}/history", tok=w.admin)[1]["items"]][-1] == "Blurry photo"
    assert w.api.get(f"/api/admin/listings/{pid}/history", tok=st)[0] == 403


# ---------- gateway-style payment demo (Part 3 section 4) ----------
def _hook(w, payload, event_id=None):
    raw = json.dumps(payload).encode()
    h = {"X-Signature": hmac.new(b"whsec", raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}
    if event_id: h["X-Event-Id"] = event_id
    return w.api.c.post("/api/payments/webhook", data=raw, headers=h)


def test_gateway_checkout_verifies_signature_and_handles_failure(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 2)
    oid, ref, gw = r["orders"][0]["id"], r["payment"]["ref"], r["payment"]["gateway_order_id"]
    assert gw.startswith("order_")
    # the browser cannot fake a payment: a made-up signature is rejected and the order stays unpaid
    forged = {"razorpay_payment_id": "pay_fake", "razorpay_order_id": gw, "razorpay_signature": "0" * 64}
    assert w.api.post(f"/api/payments/{ref}/verify", forged, tok=c)[0] == 400
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["status"] == "pending_payment"
    # a declined payment is recorded as failed; the order can be paid again with a fresh payment
    gw_err = w.api.post(f"/api/payments/{ref}/mock-checkout?result=failed", tok=c)[1]
    assert "error" in gw_err
    assert w.api.post(f"/api/payments/{ref}/verify", gw_err, tok=c)[1]["status"] == "failed"
    retry = w.api.post(f"/api/orders/{oid}/pay", tok=c)[1]["ref"]
    assert retry != ref
    # a genuine (server-signed) success confirms the order
    good = w.api.post(f"/api/payments/{retry}/mock-checkout", tok=c)[1]
    v = w.api.post(f"/api/payments/{retry}/verify", good, tok=c)[1]
    assert v["status"] == "paid" and v["gateway_payment_id"] == good["razorpay_payment_id"]
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["status"] == "confirmed"
    # someone else's payment is invisible to another customer
    c2, _ = w.customer()
    assert w.api.post(f"/api/payments/{retry}/mock-checkout", tok=c2)[0] == 404


def test_gateway_events_are_processed_once(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 1)
    ref, gw, amount = r["payment"]["ref"], r["payment"]["gateway_order_id"], r["payment"]["amount"]
    ev = {"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_evt1", "order_id": gw, "amount": round(amount * 100)}}}}
    assert _hook(w, ev, "evt-1").status_code == 200
    again = _hook(w, ev, "evt-1")
    assert again.status_code == 200 and again.get_json()["duplicate"] is True
    # an event for a different amount is refused, never trusted
    other = {"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_evt2", "order_id": gw, "amount": 100}}}}
    assert _hook(w, other, "evt-2").status_code == 409
    # unknown event types are acknowledged and ignored
    assert _hook(w, {"event": "payment.authorized"}, "evt-3").get_json() == {"ignored": "payment.authorized"}
    assert w.api.get(f"/api/orders/{r['orders'][0]['id']}", tok=c)[1]["status"] == "confirmed"


def test_admin_reports_summarise_sales_delivery_and_payments(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=6)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 2)
    w.pay(c, r["payment"]["ref"])
    code, rep = w.api.get("/api/admin/reports", tok=w.admin)
    assert code == 200
    assert rep["sales"]["orders"] == 1 and rep["sales"]["by_type"]["retail"]["count"] == 1
    assert rep["sales"]["top_sellers"][0]["name"]
    assert rep["payments"]["by_status"]["paid"] == 1
    assert rep["delivery"]["success_rate"] is None  # nothing delivered yet
    assert w.api.get("/api/admin/reports", tok=c)[0] == 403


# ---------- failed attempts, return to seller, notifications, zones, commission, provider refunds ----------
def test_failed_attempts_return_to_seller_and_restore_stock(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=10)
    c, a = w.customer(); dp, dpid = w.partner()
    _, r = buy(w, c, a, pid, 2); oid = r["orders"][0]["id"]
    assert w.pay(c, r["payment"]["ref"])[0] == 200
    for s_ in ("preparing", "ready_for_pickup"): assert w.api.post(f"/api/vendor/orders/{oid}/status", {"status": s_}, tok=st)[0] == 200
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["delivery"]["status"] == "offered"
    for x in ("accept", "pickup", "in_transit"): assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": x}, tok=dp)[0] == 200
    code, o = w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "attempt", "reason": "Gate locked"}, tok=dp)
    assert code == 200 and o["delivery"]["status"] == "attempted"
    o = w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "attempt"}, tok=dp)[1]
    assert o["delivery"]["attempts"] == 2
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "in_transit"}, tok=dp)[0] == 200
    assert w.api.post(f"/api/delivery/jobs/{oid}/update", {"action": "fail", "reason": "Refused"}, tok=dp)[0] == 200
    # only a failed delivery can be returned; returning it restores stock and queues the refund
    assert w.api.post(f"/api/admin/orders/{oid}/return", {"reason": "Customer refused"}, tok=w.admin)[0] == 200
    o = w.api.get(f"/api/orders/{oid}", tok=w.admin)[1]
    assert o["status"] == "returned" and o["payment"]["status"] == "refund_pending"
    assert w.app.extensions["db"].products.find_one({"_id": pid})["stock"] == 10
    assert w.api.post(f"/api/admin/orders/{oid}/return", {}, tok=w.admin)[0] == 409
    assert any("returned" in n["body"] for n in w.api.get("/api/notifications", tok=c)[1]["items"])


def test_notifications_reach_both_sides_and_can_be_read(w):
    st, _ = w.vendor("seller"); pid = w.listing(st)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 1)
    w.pay(c, r["payment"]["ref"])
    cn = w.api.get("/api/notifications", tok=c)[1]; sn = w.api.get("/api/notifications", tok=st)[1]
    assert any("payment" in n["body"] for n in cn["items"]) and any("payment" in n["body"] for n in sn["items"])
    assert w.api.post(f"/api/notifications/{cn['items'][0]['id']}/read", tok=c)[0] == 200
    assert w.api.post("/api/notifications/read-all", tok=c)[0] == 200
    assert w.api.get("/api/notifications", tok=c)[1]["unread"] == 0
    # one user cannot touch another user's notifications
    w.api.post(f"/api/notifications/{sn['items'][0]['id']}/read", tok=c)
    assert w.api.get("/api/notifications", tok=st)[1]["unread"] > 0
    assert w.app.extensions["db"].outbox.count_documents({"channel": "email"}) > 0


def test_admin_settings_zones_commission_and_templates(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=20)
    c, a = w.customer()
    code, s = w.api.put("/api/system/settings", {"delivery_districts": ["Adilabad"], "commission_percent": 10}, tok=w.sysadmin)
    assert code == 200 and s["delivery_districts"] == ["Adilabad"] and s["commission_percent"] == 10
    s_, r = buy(w, c, a, pid, 1)  # the customer lives in Hyderabad, outside the zone
    assert s_ == 422 and r["error"]["code"] == "outside_zone"
    assert w.api.put("/api/system/settings", {"commission_percent": 60}, tok=w.sysadmin)[0] == 422
    assert w.api.put("/api/system/settings", {"notification_templates": {"nope": "x"}}, tok=w.sysadmin)[0] == 422
    assert w.api.put("/api/system/settings", {"delivery_districts": ["Adilabad", "Hyderabad"],
                                              "notification_templates": {"payment_confirmed": "Paid {order_no}!"}}, tok=w.sysadmin)[0] == 200
    _, r = buy(w, c, a, pid, 1)
    w.pay(c, r["payment"]["ref"])
    assert any(n["body"].startswith("Paid VC") for n in w.api.get("/api/notifications", tok=c)[1]["items"])
    rep = w.api.get("/api/admin/reports", tok=w.admin)[1]
    seller = rep["payouts"]["by_seller"][0]
    assert rep["payouts"]["commission_percent"] == 10 and seller["commission"] == round(seller["total"] * 0.1, 2)


def test_provider_refund_webhook_confirms_refund_once(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, stock=10)
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 1); oid = r["orders"][0]["id"]
    w.pay(c, r["payment"]["ref"])
    gw_payment = w.app.extensions["db"].payments.find_one({"_id": r["payment"]["ref"]})["gateway_ref"]
    o = w.api.post(f"/api/admin/orders/{oid}/refund", {"reason": "damaged"}, tok=w.admin)[1]
    rid = o["payment"]["refunds"][0]["id"]
    ev = {"event": "refund.processed", "payload": {"refund": {"entity": {"id": "rfnd_gw_1", "payment_id": gw_payment, "notes": {"vc_refund_id": rid}}}}}
    assert _hook(w, ev, "rf-1").status_code == 200
    assert w.api.get(f"/api/orders/{oid}", tok=c)[1]["payment"]["status"] == "refunded"
    assert _hook(w, ev, "rf-1").get_json()["duplicate"] is True
    assert w.api.post(f"/api/admin/refunds/{rid}/mock-confirm", tok=w.admin)[1]["status"] == "processed"  # no double refund


def test_wholesale_price_above_retail_needs_admin_exception(w):
    st, _ = w.vendor("seller"); pid = w.listing(st, price=100)
    assert w.api.put(f"/api/vendor/products/{pid}", {"wholesale_price": 120}, tok=st)[0] == 422
    assert w.api.post(f"/api/admin/listings/{pid}/wholesale-exception", {"reason": "x"}, tok=st)[0] == 403
    assert w.api.post(f"/api/admin/listings/{pid}/wholesale-exception", {}, tok=w.admin)[0] == 422
    assert w.api.post(f"/api/admin/listings/{pid}/wholesale-exception", {"reason": "Bulk packaging costs more"}, tok=w.admin)[0] == 200
    code, p = w.api.put(f"/api/vendor/products/{pid}", {"wholesale_price": 120}, tok=st)
    assert code == 200 and p["wholesale_price"] == 120
    assert any(x["action"] == "listing.wholesale_exception" for x in w.api.get("/api/system/audit?entity=product", tok=w.sysadmin)[1]["items"])


def test_security_headers_request_ids_and_rate_limits(w):
    code, body = w.api.get("/api/ready")
    assert code == 200 and body == {"status": "ready"}
    r = w.api.c.get("/api/health", headers={"X-Request-Id": "trace-123"})
    assert r.headers["X-Request-Id"] == "trace-123" and r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    # audit entries carry the request id, so an admin action can be traced to its request
    st, _ = w.vendor("seller")
    w.api.c.post("/api/auth/login", json={"email": "nobody@vandhan.test", "password": "Wrong@123"}, headers={"X-Request-Id": "req-audit-1"})
    # rate limiting on login: switch it on for this test only
    w.app.config["RATE_LIMITS_ENABLED"] = True
    import app.core as core
    core._rl_hits.clear()
    codes = [w.api.post("/api/auth/login", {"email": "x@vandhan.test", "password": "Wrong@123"})[0] for _ in range(11)]
    w.app.config["RATE_LIMITS_ENABLED"] = False
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_legacy_password_hashes_are_upgraded_to_bcrypt_on_login(w):
    from werkzeug.security import generate_password_hash
    db = w.app.extensions["db"]
    st, sid = w.vendor("seller")
    email = db.users.find_one({"_id": sid})["email"]
    db.users.update_one({"_id": sid}, {"$set": {"password_hash": generate_password_hash(PW)}})
    assert w.api.post("/api/auth/login", {"email": email, "password": PW})[0] == 200
    assert db.users.find_one({"_id": sid})["password_hash"].startswith("$2")
    assert w.api.post("/api/auth/login", {"email": email, "password": PW})[0] == 200


def test_language_preference_accepts_hindi_and_rejects_unknown(w):
    c, _ = w.customer()
    assert w.api.put("/api/me", {"language": "hi"}, tok=c)[1]["language"] == "hi"
    assert w.api.put("/api/me", {"language": "fr"}, tok=c)[0] == 422


def test_notifications_follow_the_users_language(w):
    st, sid = w.vendor("seller"); pid = w.listing(st)
    assert w.api.put("/api/me", {"language": "hi"}, tok=st)[0] == 200
    c, a = w.customer()
    _, r = buy(w, c, a, pid, 1)
    w.pay(c, r["payment"]["ref"])
    bodies = [n["body"] for n in w.api.get("/api/notifications", tok=st)[1]["items"]]
    assert any("भुगतान" in b for b in bodies), bodies
    assert w.api.put("/api/me", {"language": "te"}, tok=st)[0] == 200
    _, r2 = buy(w, c, a, pid, 1)
    w.pay(c, r2["payment"]["ref"])
    assert any("చెల్లింపు" in n["body"] for n in w.api.get("/api/notifications", tok=st)[1]["items"])


def test_login_with_email_or_mobile_number(w):
    c, _ = w.customer()
    me = w.api.get("/api/me", tok=c)[1]
    email = w.app.extensions["db"].users.find_one({"_id": me["id"]})["email"]
    phone = me["phone"]
    assert w.api.post("/api/auth/login", {"identifier": email, "password": PW})[0] == 200
    assert w.api.post("/api/auth/login", {"identifier": phone, "password": PW})[0] == 200
    assert w.api.post("/api/auth/login", {"identifier": f"+91 {phone[:5]} {phone[5:]}", "password": PW})[0] == 200
    assert w.api.post("/api/auth/login", {"identifier": f"0{phone}", "password": PW})[0] == 200
    assert w.api.post("/api/auth/login", {"identifier": phone, "password": "Wrong@123"})[0] == 401
    assert w.api.post("/api/auth/login", {"identifier": "12345", "password": PW})[0] == 422


def test_mobile_number_must_be_unique_at_registration(w):
    s, r = w.api.post("/api/auth/register", {"name": "Dup Phone", "email": "dup-phone@x.com", "password": PW, "phone": w.api.get("/api/me", tok=w.customer()[0])[1]["phone"]})
    assert s == 409 and r["error"]["code"] == "phone_taken"
