"""Checkout, wholesale orders, payments, order lifecycle, delivery, dealer receiving."""
import hmac, hashlib, random, math
from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, g, jsonify, current_app
from .core import *
from .routes_catalog import vendor_map, sync_stock_status, cart_view

bp = Blueprint("orders", __name__, url_prefix="/api")
VENDOR_NEXT = {"confirmed": ["preparing"], "preparing": ["ready_for_pickup"]}
CANCELLABLE = ("pending_payment", "confirmed", "preparing", "ready_for_pickup")
VENDOR = dict(roles=("seller", "dealer"), approved=True)


# ---------- stock ----------
def reserve(pid, qty):
    r = db().products.update_one({"_id": pid, "status": "active", "stock": {"$gte": qty}}, {"$inc": {"stock": -qty}})
    if r.modified_count: sync_stock_status(pid)
    return bool(r.modified_count)


def release(pid, qty, order=None):
    """Put reserved units back. Pass `order` when a real order is being cancelled so the movement is written to the ledger."""
    p = db().products.find_one({"_id": pid})
    if not p: return
    oid = order["_id"] if order else None
    if p["status"] == "archived" and p.get("source"):  # listing gone: units go back to dealer inventory
        db().inventory.update_one({"_id": p["source"]["inventory_id"]}, {"$inc": {"available": qty, "listed": -qty}})
        if order: log_move(p["vendor_id"], "unlisted", qty, inventory_id=p["source"]["inventory_id"], reason="Order cancelled; listing archived", order_id=oid)
    else:
        db().products.update_one({"_id": pid}, {"$inc": {"stock": qty}})
        sync_stock_status(pid)
        if order: log_move(p["vendor_id"], "return", qty, product_id=pid, reason="Order cancelled: " + (order.get("cancel_reason") or "stock restored"), order_id=oid)


# ---------- order state ----------
def least_busy_partner():
    candidates = list(db().users.find({"role": "delivery_partner", "status": "active"}))
    if not candidates:
        return None
    active = {"$in": ["confirmed", "preparing", "ready_for_pickup", "in_transit"]}
    return min(candidates, key=lambda u: db().orders.count_documents({"status": active, "$or": [
        {"delivery.partner_id": u["_id"]}, {"delivery.offered_partner_id": u["_id"]},
    ]}))


def _partner_load(partner_id, order_id):
    return db().orders.count_documents({
        "_id": {"$ne": order_id},
        "status": {"$in": ["confirmed", "preparing", "ready_for_pickup", "in_transit"]},
        "$or": [{"delivery.partner_id": partner_id}, {"delivery.offered_partner_id": partner_id}],
    })


def _distance_km(a, b):
    radius = 6371.0
    lat1, lat2 = math.radians(a["latitude"]), math.radians(b["latitude"])
    dlat = lat2 - lat1
    dlon = math.radians(b["longitude"] - a["longitude"])
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(min(1, math.sqrt(value)))


def offer_nearest_partner(o, exclude=()):
    excluded = set(exclude) | set(o.get("delivery", {}).get("declined_partner_ids", []))
    candidates = [u for u in db().users.find({"role": "delivery_partner", "status": "active"})
                  if u["_id"] not in excluded and is_approved(u)]
    if not candidates:
        return o

    destination = o.get("delivery", {}).get("destination_location")
    fresh_since = ago(minutes=30)
    nearby = [(u, u.get("delivery_location", {})) for u in candidates
              if u.get("delivery_location", {}).get("updated_at", "") >= fresh_since]
    ranked = []
    if destination:
        ranked = [(u, _distance_km(destination, location)) for u, location in nearby
                  if location.get("latitude") is not None and location.get("longitude") is not None]
    if ranked:
        chosen = min(ranked, key=lambda item: (item[1], _partner_load(item[0]["_id"], o["_id"])))[0]
    else:
        target_district = (o.get("shipping", {}).get("district") or "").strip().casefold()
        same_district = [u for u in candidates
                         if target_district and (u.get("delivery_location", {}).get("district") or "").strip().casefold() == target_district]
        pool = same_district or candidates
        chosen = min(pool, key=lambda u: (_partner_load(u["_id"], o["_id"]), u.get("created_at", "")))

    delivery = dict(o.get("delivery", {}))
    delivery.update(status="offered", partner_id=None, offered_partner_id=chosen["_id"],
                    location=None, location_updated_at=None, eta_at=None)
    result = db().orders.update_one(
        {"_id": o["_id"], "status": "ready_for_pickup", "delivery.status": "unassigned"},
        {"$set": {"delivery": delivery, "updated_at": now()}}
    )
    if not result.modified_count:
        return db().orders.find_one({"_id": o["_id"]})
    audit("delivery.offer", "order", o["_id"], after={"partner_id": chosen["_id"]})
    notify(chosen["_id"], "delivery_assigned", order_no=o["order_no"], order_id=o["_id"])
    return db().orders.find_one({"_id": o["_id"]})


def set_status(o, new, note=None, extra=None):
    """Optimistic transition: fails with 409 if someone else changed the order first. Always audited."""
    ev = {"status": new, "at": now(), "by": g.user["_id"] if getattr(g, "user", None) else "system", "note": note}
    fields = dict(extra or {})
    delivery = dict(fields.get("delivery", o.get("delivery", {})))
    if new in ("cancelled", "delivered", "delivery_failed", "returned"):
        delivery.update(location=None, location_updated_at=None, eta_at=None)
        fields["delivery"] = delivery
    r = db().orders.update_one({"_id": o["_id"], "status": o["status"]},
                               {"$set": {"status": new, "updated_at": now(), **fields}, "$push": {"history": ev}})
    if not r.modified_count:
        raise ApiError(409, "conflict", "This order was just updated. Reload and try again.")
    audit(f"order.{new}", "order", o["_id"], before={"status": o["status"]}, after={"status": new}, note=note)
    for who in {o["buyer_id"], o["vendor_id"]}:
        notify(who, "order_status", order_no=o["order_no"], status=new.replace("_", " "), order_id=o["_id"])
    return db().orders.find_one({"_id": o["_id"]})


def new_order(**kw):
    destination = kw.pop("delivery_destination", None)
    delivery = {"status": "unassigned", "partner_id": None, "destination_location": destination,
                "expected_delivery_at": later(5)}
    o = {"_id": uid(), "order_no": f"VC{datetime.now(timezone.utc):%y%m%d}-{uid()[:5].upper()}", "status": "pending_payment",
         "delivery": delivery, "delivery_otp": f"{random.randint(0, 9999):04d}",
         "history": [{"status": "pending_payment", "at": now(), "by": g.user["_id"], "note": None}], "currency": "INR", "tax": 0,
         "received": None, "created_at": now(), "updated_at": now(), **kw}
    db().orders.insert_one(o)
    audit("order.create", "order", o["_id"], after={"type": o["type"], "total": o["total"]})
    return o


def cancel_order(o, reason, force_states=CANCELLABLE):
    if o["status"] not in force_states:
        raise ApiError(409, "bad_state", f"An order that is {o['status']} cannot be cancelled.")
    if o["payment"]["status"] == "credit_settled":
        raise ApiError(409, "bad_state", "Credit has already been settled. Handle any refund outside the app.")
    paid = o["payment"]["status"] in ("paid", "on_credit")
    if o["payment"]["status"] == "paid":
        pay = dict(o["payment"], status="refund_pending")
    elif o["payment"]["method"] == "cash_on_delivery" and o["payment"]["status"] == "cod_pending":
        pay = dict(o["payment"], status="cancelled")
    else:
        pay = o["payment"]
    o2 = set_status(o, "cancelled", reason, {"payment": pay, "cancel_reason": reason,
                                            "delivery": {"status": "unassigned", "partner_id": None}})
    o["cancel_reason"] = reason
    for i in o["items"]: release(i["product_id"], i["quantity"], o)
    if paid: audit("payment.refund_pending", "order", o["_id"], note=reason)
    if pay["status"] == "cancelled": audit("payment.cod_cancelled", "order", o["_id"], note=reason)
    return o2


def expire_unpaid():
    s, n = settings(), 0
    q = {"status": "pending_payment", "$or": [
        {"payment.status": {"$in": ["created", "failed"]}, "created_at": {"$lt": ago(minutes=s["unpaid_expiry_minutes"])}},
        {"payment.status": "credit_pending", "created_at": {"$lt": ago(hours=s["credit_expiry_hours"])}}]}
    for o in db().orders.find(q):
        try: cancel_order(o, "Expired: payment/approval not completed in time"); n += 1
        except ApiError: pass
    return n


# ---------- views (each role sees only what it needs) ----------
def order_view(o, u):
    uid_, role = u["_id"], u["role"]
    staff = role in STAFF
    buyer, vendor = o["buyer_id"] == uid_, o["vendor_id"] == uid_
    partner = o["delivery"].get("partner_id") == uid_
    delivery_offer = role == "delivery_partner" and o["status"] == "ready_for_pickup" and (
        o["delivery"].get("status") == "offered" and o["delivery"].get("offered_partner_id") == uid_)
    v = {k: o[k] for k in ("order_no", "type", "items", "subtotal", "delivery_fee", "total", "status", "history", "notes",
                           "created_at", "updated_at", "received", "cancel_reason", "buyer_role", "vendor_role", "currency", "tax", "tax_percent",
                           "moq_applied", "price_tier") if k in o}
    v["id"] = o["_id"]
    if (buyer or vendor or staff) and o.get("return_request"):
        v["return_request"] = o["return_request"]
    v["delivery"] = {k: o["delivery"].get(k) for k in ("status", "partner_id", "assigned_at", "delivered_at",
                                                         "failure_reason", "proof_url", "attempts", "expected_delivery_at")}
    if buyer or partner or staff:
        v["delivery"].update({k: o["delivery"].get(k) for k in ("location", "location_updated_at", "eta_at")})
    if buyer and o["delivery"].get("partner_id"):
        partner_user = db().users.find_one({"_id": o["delivery"]["partner_id"]})
        if partner_user:
            v["delivery"]["partner_name"] = partner_user.get("name")
            v["delivery"]["partner_phone"] = partner_user.get("phone")
    if not (buyer or staff): v["delivery"].pop("proof_url", None) if not partner else None
    if buyer or vendor or partner or staff or delivery_offer:
        v["payment"] = {"method": o["payment"]["method"], "status": o["payment"]["status"],
                        **{k: o["payment"][k] for k in ("due_date", "credit_days", "paid_at") if k in o["payment"]},
                        **({"ref": o["payment"].get("ref")} if buyer or staff else {})}
        if staff and o["payment"].get("ref"):
            pdoc = db().payments.find_one({"_id": o["payment"]["ref"]}) or {}
            v["payment"]["refunds"] = [r for r in pdoc.get("refunds", []) if r["order_id"] == o["_id"]]
    if buyer: v["delivery_otp"] = o["delivery_otp"] if o["status"] in ("in_transit",) else None
    live = o["status"] not in ("pending_payment", "cancelled")
    if buyer or staff or ((vendor or partner) and live):
        v["shipping"] = o["shipping"]
    elif delivery_offer:
        v["shipping"] = {"district": o["shipping"].get("district"), "state": o["shipping"].get("state")}
    vm = vendor_map([o["vendor_id"], o["buyer_id"]])
    v["vendor"] = {"name": vm.get(o["vendor_id"], {}).get("name"), "district": vm.get(o["vendor_id"], {}).get("district")}
    if staff or vendor or partner or delivery_offer:
        app = db().applications.find_one({"_id": o["vendor_id"]})
        vu = db().users.find_one({"_id": o["vendor_id"]})
        if staff or vendor or ((partner or delivery_offer) and live):
            v["pickup"] = {"name": v["vendor"]["name"], "phone": (app or {}).get("profile", {}).get("contact_phone") or vu["phone"],
                           "address": (app or {}).get("profile", {}).get("address")}
        elif delivery_offer:
            v["pickup"] = {"name": v["vendor"]["name"], "district": v["vendor"]["district"]}
    if vendor or staff: v["buyer"] = {"name": vm.get(o["buyer_id"], {}).get("name")}
    return v


def my_order(oid):
    """Fetch an order the caller is party to. Anything else is a 404 (blocks ID-guessing)."""
    o = db().orders.find_one({"_id": oid})
    u = g.user
    ok = o and (o["buyer_id"] == u["_id"] or o["vendor_id"] == u["_id"] or o["delivery"].get("partner_id") == u["_id"]
                or u["role"] in STAFF)
    if not ok: raise ApiError(404, "not_found", "Order not found.")
    return o


# ---------- payments ----------
def make_payment(orders, method):
    amount = round(sum(o["total"] for o in orders), 2)
    ref = "PAY" + uid()[:12].upper()
    gw_order = ("order_" + uid()[:14]) if method == "online" else None  # the gateway's order id, created on our backend
    db().payments.insert_one({"_id": ref, "order_ids": [o["_id"] for o in orders], "amount": amount, "method": method,
                              "status": "created", "gateway_order_id": gw_order, "gateway_ref": None, "refunds": [], "created_at": now()})
    for o in orders:
        db().orders.update_one({"_id": o["_id"]}, {"$set": {"payment": {"ref": ref, "method": method, "status": "created"}}})
    audit("payment.create", "payment", ref, after={"amount": amount})
    return {"ref": ref, "amount": amount, "status": "created", "gateway_order_id": gw_order,
            "key_id": current_app.config["PAYMENT_KEY_ID"] if gw_order else None, "currency": "INR"}


def settle_payment(ref, ok, gateway_ref=None, amount=None):
    """Single trusted path for payment success. Idempotent; verifies amount; never driven by browser state."""
    pay = db().payments.find_one({"_id": ref})
    if not pay: raise ApiError(404, "not_found", "Unknown payment.")
    if amount is not None and round(float(amount), 2) != pay["amount"]:
        audit("payment.amount_mismatch", "payment", ref, note=f"expected {pay['amount']} got {amount}")
        raise ApiError(409, "amount_mismatch", "Paid amount does not match the order total.")
    if pay["status"] == "paid": return pay
    new = "paid" if ok else "failed"
    r = db().payments.update_one({"_id": ref, "status": {"$in": ["created", "failed"]}},
                                 {"$set": {"status": new, "gateway_ref": gateway_ref, "settled_at": now()}})
    if not r.modified_count: return db().payments.find_one({"_id": ref})
    audit(f"payment.{new}", "payment", ref, before={"status": pay["status"]}, after={"status": new})
    if ok:
        for oid in pay["order_ids"]:
            o = db().orders.find_one({"_id": oid})
            if o and o["payment"].get("ref") == ref:
                notify(o["buyer_id"], "payment_confirmed", order_no=o["order_no"], order_id=oid)
                notify(o["vendor_id"], "payment_confirmed", order_no=o["order_no"], order_id=oid)
    for oid in pay["order_ids"]:
        o = db().orders.find_one({"_id": oid})
        if o["payment"].get("ref") != ref: continue
        o["payment"]["status"] = new
        if o["status"] == "pending_payment" and ok:
            set_status(o, "confirmed", "Payment verified", {"payment": o["payment"]})
        elif o["status"] == "cancelled" and ok:  # paid after expiry -> must be refunded
            o["payment"]["status"] = "refund_pending"
            db().orders.update_one({"_id": oid}, {"$set": {"payment": o["payment"]}})
            audit("payment.late_paid", "order", oid)
        else:
            db().orders.update_one({"_id": oid}, {"$set": {"payment": o["payment"]}})
    return db().payments.find_one({"_id": ref})


def _signature(order_id, payment_id):
    """Razorpay's documented scheme: HMAC-SHA256 of "order_id|payment_id" using the key secret."""
    return hmac.new(current_app.config["PAYMENT_KEY_SECRET"].encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def _mock_only():
    if current_app.config["PAYMENT_MODE"] != "mock": raise ApiError(404, "not_found", "Not available.")


def _owned_payment(ref):
    pay = db().payments.find_one({"_id": ref})
    o = db().orders.find_one({"_id": pay["order_ids"][0]}) if pay else None
    if not pay or not o or o["buyer_id"] != g.user["_id"]: raise ApiError(404, "not_found", "Payment not found.")
    return pay


def _pay_view(p):
    return {"ref": p["_id"], "status": p["status"], "amount": p["amount"], "gateway_order_id": p.get("gateway_order_id"),
            "gateway_payment_id": p.get("gateway_ref")}


@bp.post("/payments/webhook")
def payment_webhook():
    """Server-to-server gateway callback. Signature is checked first; each event id is processed once."""
    sig = request.headers.get("X-Signature", "")
    want = hmac.new(current_app.config["PAYMENT_WEBHOOK_SECRET"].encode(), request.get_data(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, want): raise ApiError(401, "bad_signature", "Invalid signature.")
    d = body()
    event_id = request.headers.get("X-Event-Id") or d.get("event_id")
    if event_id and db().webhook_events.find_one({"_id": str(event_id)}):
        return jsonify({"duplicate": True}), 200  # already handled; gateways retry, so answer 200
    ev = d.get("event")
    if ev in ("refund.processed", "refund.failed"):
        ent = ((d.get("payload") or {}).get("refund") or {}).get("entity") or {}
        rid = (ent.get("notes") or {}).get("vc_refund_id")
        pay = db().payments.find_one({"gateway_ref": ent.get("payment_id"), "refunds.id": rid}) if rid and ent.get("payment_id") else None
        if not pay: raise ApiError(404, "not_found", "Unknown refund.")
        settle_refund(pay, rid, ev == "refund.processed", ent.get("id"))
        out_ = {"refund": rid, "status": "processed" if ev == "refund.processed" else "failed"}
    elif ev is not None:  # gateway-style payment event
        if ev not in ("payment.captured", "order.paid", "payment.failed"):
            return jsonify({"ignored": ev}), 200
        ent = ((d.get("payload") or {}).get("payment") or {}).get("entity") or {}
        if not ent.get("order_id"): raise ApiError(422, "validation_error", "payload.payment.entity.order_id is required")
        pay = db().payments.find_one({"gateway_order_id": ent["order_id"]})
        if not pay: raise ApiError(404, "not_found", "Unknown payment.")
        ok = ev != "payment.failed"
        p = settle_payment(pay["_id"], ok, ent.get("id"), ent["amount"] / 100 if ok and ent.get("amount") is not None else None)
        out_ = {"ref": p["_id"], "status": p["status"]}
    else:  # simple form: {ref, status, amount}
        p = settle_payment(text(d, "ref"), d.get("status") == "success", d.get("gateway_ref"), d.get("amount"))
        out_ = {"ref": p["_id"], "status": p["status"]}
    if event_id: db().webhook_events.insert_one({"_id": str(event_id), "at": now(), "event": ev})
    return jsonify(out_)


def settle_refund(pay, rid, ok, gateway_refund_id=None):
    """Provider confirmation for a refund request. Idempotent. The order changes only when the provider confirms."""
    r = next((x for x in pay.get("refunds", []) if x["id"] == rid), None)
    if not r: raise ApiError(404, "not_found", "Unknown refund.")
    if r["status"] in ("processed", "failed"): return r
    new = "processed" if ok else "failed"
    db().payments.update_one({"_id": pay["_id"], "refunds.id": rid},
                             {"$set": {"refunds.$.status": new, "refunds.$.gateway_refund_id": gateway_refund_id, "refunds.$.settled_at": now()}})
    o = db().orders.find_one({"_id": r["order_id"]})
    if ok:
        db().orders.update_one({"_id": o["_id"]}, {"$set": {"payment.status": "refunded", "updated_at": now()},
                               "$push": {"history": {"status": o["status"], "at": now(), "by": "system", "note": f"Refund {r['amount']} confirmed by payment provider"}}})
        audit("payment.refunded", "order", o["_id"], before={"payment": "refund_pending"}, after={"payment": "refunded", "amount": r["amount"]}, note=gateway_refund_id)
        notify(o["buyer_id"], "refund_processed", amount=r["amount"], order_no=o["order_no"], order_id=o["_id"])
    else:
        audit("payment.refund_failed", "order", o["_id"], note=gateway_refund_id)
    return {**r, "status": new}


def return_to_seller(o, reason):
    """A failed delivery goes back to the seller: stock is restored and any money paid is queued for refund."""
    if o["status"] != "delivery_failed": raise ApiError(409, "bad_state", "Only failed deliveries can be returned to the seller.")
    if o["payment"]["status"] == "paid":
        pay = dict(o["payment"], status="refund_pending")
    elif o["payment"]["method"] == "cash_on_delivery" and o["payment"]["status"] == "cod_pending":
        pay = dict(o["payment"], status="cancelled")
    else:
        pay = o["payment"]
    o2 = set_status(o, "returned", reason, {"payment": pay, "cancel_reason": reason, "delivery": {**o["delivery"], "status": "returned"}})
    for i in o["items"]: release(i["product_id"], i["quantity"], o)
    if pay["status"] == "cancelled": audit("payment.cod_cancelled", "order", o["_id"], note=reason)
    return o2


@bp.post("/payments/<ref>/mock-checkout")
@auth(roles=("customer", "dealer"))
def mock_checkout(ref):
    """Demo gateway checkout sheet (dev only). Returns what a real gateway SDK hands the browser:
    a payment id plus a signature made with the key secret, or an error. The browser never signs anything itself."""
    _mock_only()
    pay = _owned_payment(ref)
    if pay["status"] not in ("created", "failed"): raise ApiError(409, "bad_state", "This payment is already settled.")
    pid = "pay_" + uid()[:14]
    if request.args.get("result", "success") == "success":
        return jsonify({"razorpay_payment_id": pid, "razorpay_order_id": pay["gateway_order_id"],
                        "razorpay_signature": _signature(pay["gateway_order_id"], pid)})
    return jsonify({"error": {"code": "BAD_REQUEST_ERROR", "description": "Payment declined by the bank (demo).",
                              "payment_id": pid, "order_id": pay["gateway_order_id"]}})


@bp.post("/payments/<ref>/verify")
@auth(roles=("customer", "dealer"))
def verify_payment(ref):
    """The browser hands back the gateway response. The signature is checked here; an order is only marked paid after that."""
    pay, d = _owned_payment(ref), body()
    if d.get("error") is not None:
        err = d["error"] if isinstance(d["error"], dict) else {}
        settle_payment(ref, False, str(err.get("payment_id") or "")[:60] or None)
    else:
        pid = text(d, "razorpay_payment_id", max=60)
        oid = text(d, "razorpay_order_id", max=60)
        sig = text(d, "razorpay_signature", max=128)
        if oid != pay.get("gateway_order_id") or not hmac.compare_digest(sig, _signature(oid, pid)):
            audit("payment.signature_failed", "payment", ref, note=pid)
            raise ApiError(400, "bad_signature", "Payment verification failed. The payment was not accepted.")
        settle_payment(ref, True, pid, pay["amount"])
    return jsonify(_pay_view(db().payments.find_one({"_id": ref})))


@bp.post("/orders/<oid>/pay")
@auth(roles=("customer", "dealer"))
def retry_pay(oid):
    o = my_order(oid)
    if o["buyer_id"] != g.user["_id"] or o["status"] != "pending_payment" or o["payment"]["method"] != "online":
        raise ApiError(409, "bad_state", "This order is not waiting for online payment.")
    return jsonify(make_payment([o], "online"))


# ---------- checkout (retail) ----------
@bp.post("/checkout")
@auth(roles=("customer", "dealer"))
def checkout():
    d, s = body(), settings()
    method = text(d, "payment_method", required=False, choices=("online", "cash_on_delivery"), default="online")
    expire_unpaid()
    addr = next((a for a in g.user["addresses"] if a["id"] == d.get("address_id")), None)
    if not addr: raise ApiError(422, "validation_error", "address_id: choose a saved delivery address", {"address_id": "required"})
    check_zone(addr["district"])
    cart = cart_view(g.user["_id"])
    if not cart["items"]: raise ApiError(422, "empty_cart", "Your cart is empty.")
    bad = [i for i in cart["items"] if i["issue"]]
    if bad: raise ApiError(422, "cart_issues", "Fix unavailable items in your cart first.", {"items": [i["product_id"] for i in bad]})
    groups = {}
    for i in cart["items"]: groups.setdefault(i["product"]["vendor"]["id"], []).append(i)
    reserved = []
    try:
        for items in groups.values():
            for i in items:
                if not reserve(i["product_id"], i["quantity"]):
                    raise ApiError(409, "stock_changed", f"{i['product']['name']} just sold out or has less stock.")
                reserved.append((i["product_id"], i["quantity"]))
    except ApiError:
        for pid, q in reserved: release(pid, q)  # nothing was ordered yet, so nothing goes in the ledger
        raise
    orders = []
    for vid, items in groups.items():
        lines = [{"product_id": i["product_id"], "name": i["product"]["name"], "unit": i["product"]["unit"], "quantity": i["quantity"],
                  "unit_price": i["product"]["retail_price"], "line_total": i["line_total"],
                  "photo": (i["product"]["photos"] or [None])[0]} for i in items]
        sub = round(sum(l["line_total"] for l in lines), 2)
        orders.append(new_order(type="retail", buyer_id=g.user["_id"], buyer_role="customer", vendor_id=vid,
                                vendor_role=items[0]["product"]["vendor"]["role"], items=lines, subtotal=sub,
                                delivery_fee=s["retail_delivery_fee"], total=round(sub + s["retail_delivery_fee"], 2),
                                shipping={k: addr[k] for k in ("name", "phone", "line1", "district", "state", "pincode")},
                                delivery_destination=addr.get("location"),
                                notes=text(d, "notes", required=False, max=300),
                                payment={"method": method, "status": "created" if method == "online" else "cod_pending"}))
    for o in orders:
        for l in o["items"]: log_move(o["vendor_id"], "sale", -l["quantity"], product_id=l["product_id"], reason="Retail order " + o["order_no"], order_id=o["_id"])
    if method == "online":
        pay = make_payment(orders, "online")
    else:
        pay = None
        for o in orders:
            set_status(o, "confirmed", "Order placed with cash on delivery", {"payment": o["payment"]})
    db().carts.delete_one({"_id": g.user["_id"]})
    return jsonify({"orders": [{"id": o["_id"], "order_no": o["order_no"], "total": o["total"]} for o in orders], "payment": pay}), 201


# ---------- wholesale (dealer -> seller) ----------
def wholesale_price_for(p, qty):
    """Best price for this quantity: base wholesale price, or the highest volume tier the quantity reaches."""
    tier = {"label": "base", "min_qty": p["moq"], "unit_price": p["wholesale_price"]}
    for t in p.get("price_tiers") or []:
        if qty >= t["min_qty"]: tier = {"label": "tier", "min_qty": t["min_qty"], "unit_price": t["price"]}
    return tier


def credit_outstanding(dealer_id):
    rows = db().orders.find({"buyer_id": dealer_id, "payment.status": {"$in": ["credit_pending", "on_credit"]}, "status": {"$ne": "cancelled"}}, {"total": 1})
    return round(sum(r["total"] for r in rows), 2)


def wholesale_shipping(d):
    """Dealer confirms where the goods go: a saved address, or the approved business address by default."""
    if d.get("address_id"):
        a = next((a for a in g.user["addresses"] if a["id"] == d["address_id"]), None)
        if not a: raise ApiError(422, "validation_error", "address_id: choose one of your saved addresses", {"address_id": "invalid"})
        check_zone(a["district"])
        return {k: a[k] for k in ("name", "phone", "line1", "district", "state", "pincode")}
    app = db().applications.find_one({"_id": g.user["_id"]})["profile"]
    check_zone(app["address"]["district"])
    return {"name": app["business_name"], "phone": app["contact_phone"], **app["address"]}


@bp.get("/wholesale/quote")
@auth(roles=("dealer",), approved=True)
def wholesale_quote():
    """Server-side price preview so the browser never calculates money."""
    p = db().products.find_one({"_id": request.args.get("product_id", ""), "status": "active", "wholesale_enabled": True, "vendor_role": "seller"})
    if not p: raise ApiError(404, "not_found", "This product is not open for wholesale.")
    try: qty = int(request.args.get("quantity", ""))
    except ValueError: raise ApiError(422, "validation_error", "quantity: must be a whole number", {"quantity": "invalid"})
    if qty < p["moq"]: raise ApiError(422, "below_moq", f"Minimum order quantity is {p['moq']} {p['unit']}.")
    if qty > p["stock"]: raise ApiError(422, "exceeds_stock", f"Only {p['stock']} {p['unit']} available.")
    s, tier = settings(), wholesale_price_for(p, qty)
    sub = round(tier["unit_price"] * qty, 2)
    tax = round(sub * s["wholesale_tax_percent"] / 100, 2)
    return jsonify({"unit_price": tier["unit_price"], "price_tier": tier, "subtotal": sub, "tax_percent": s["wholesale_tax_percent"], "tax": tax,
                    "shipping": s["wholesale_shipping_fee"], "total": round(sub + tax + s["wholesale_shipping_fee"], 2)})


@bp.post("/wholesale/orders")
@auth(roles=("dealer",), approved=True)
def wholesale_order():
    d, s = body(), settings()
    expire_unpaid()
    p = db().products.find_one({"_id": text(d, "product_id"), "status": "active", "wholesale_enabled": True, "vendor_role": "seller"})
    if not p: raise ApiError(404, "not_found", "This product is not open for wholesale.")
    qty = number(d, "quantity", min=1, max=1000000, integer=True)
    if qty < p["moq"]: raise ApiError(422, "below_moq", f"Minimum order quantity is {p['moq']} {p['unit']}.")
    if qty > p["stock"]: raise ApiError(422, "exceeds_stock", f"Only {p['stock']} {p['unit']} available.")
    method = text(d, "payment_method", choices=("online", "credit_terms", "cash_on_delivery"))
    shipping = wholesale_shipping(d)
    if method == "credit_terms":
        sub0 = round(wholesale_price_for(p, qty)["unit_price"] * qty, 2)
        total0 = round(sub0 + round(sub0 * s["wholesale_tax_percent"] / 100, 2) + s["wholesale_shipping_fee"], 2)
        limit = g.user.get("credit_limit") or 0
        if limit <= 0:
            raise ApiError(422, "no_credit", "Credit terms are not enabled for your account. Pay online, or ask an admin to set your credit limit.")
        if credit_outstanding(g.user["_id"]) + total0 > limit:
            raise ApiError(422, "credit_limit", f"This order would go over your credit limit of ₹{limit:,.0f}.")
    if not reserve(p["_id"], qty): raise ApiError(409, "stock_changed", "Stock changed. Check availability and try again.")
    tier = wholesale_price_for(p, qty)  # snapshot: later listing price changes never touch this order
    sub = round(tier["unit_price"] * qty, 2)
    tax = round(sub * s["wholesale_tax_percent"] / 100, 2)
    ship = s["wholesale_shipping_fee"]
    line = {"product_id": p["_id"], "name": p["name"], "unit": p["unit"], "quantity": qty, "unit_price": tier["unit_price"],
            "line_total": sub, "photo": (p["photos"] or [None])[0]}
    o = new_order(type="wholesale", buyer_id=g.user["_id"], buyer_role="dealer", vendor_id=p["vendor_id"], vendor_role="seller",
                  items=[line], subtotal=sub, tax=tax, tax_percent=s["wholesale_tax_percent"], delivery_fee=ship, total=round(sub + tax + ship, 2),
                  moq_applied=p["moq"], price_tier=tier, notes=text(d, "notes", required=False, max=300), shipping=shipping,
                  delivery_destination=next((a.get("location") for a in g.user.get("addresses", [])
                                              if a.get("id") == d.get("address_id")), None),
                  payment={"method": method, "status": "credit_pending" if method == "credit_terms"
                           else "created" if method == "online" else "cod_pending"})
    log_move(p["vendor_id"], "dealer_bulk_sale", -qty, product_id=p["_id"], reason="Bulk order " + o["order_no"], order_id=o["_id"])
    notify(p["vendor_id"], "bulk_order", order_no=o["order_no"], qty=qty, unit=p["unit"], product=p["name"], order_id=o["_id"])
    if method == "online":
        pay = make_payment([o], "online")
    elif method == "cash_on_delivery":
        pay = None
        set_status(o, "confirmed", "Wholesale order placed with cash on delivery", {"payment": o["payment"]})
    else:
        pay = None
    return jsonify({"order": {"id": o["_id"], "order_no": o["order_no"], "total": o["total"]}, "payment": pay}), 201


# ---------- order lists / detail ----------
@bp.get("/orders")
@auth(roles=("customer", "dealer"))
def my_orders():
    q = {"buyer_id": g.user["_id"]}
    if request.args.get("status"): q["status"] = request.args["status"]
    if request.args.get("type"): q["type"] = request.args["type"]
    return jsonify(paged(db().orders, q, [("created_at", -1)], lambda o: order_view(o, g.user)))


@bp.get("/orders/<oid>")
@auth()
def get_order(oid): return jsonify(order_view(my_order(oid), g.user))


@bp.get("/orders/<oid>/messages")
@auth(roles=("customer", "dealer", "seller"))
def order_messages(oid):
    o = my_order(oid)
    if g.user["_id"] not in (o["buyer_id"], o["vendor_id"]):
        raise ApiError(404, "not_found", "Order conversation not found.")
    return jsonify(paged(db().order_messages, {"order_id": oid}, [("created_at", -1)], out))


@bp.post("/orders/<oid>/messages")
@rate_limit("order_message", 30)
@auth(roles=("customer", "dealer", "seller"))
def send_order_message(oid):
    o = my_order(oid)
    if g.user["_id"] not in (o["buyer_id"], o["vendor_id"]):
        raise ApiError(404, "not_found", "Order conversation not found.")
    message = text(body(), "message", max=2000)
    recipient_id = o["vendor_id"] if g.user["_id"] == o["buyer_id"] else o["buyer_id"]
    row = {"_id": uid(), "order_id": oid, "sender_id": g.user["_id"], "recipient_id": recipient_id,
           "sender_name": g.user.get("name", "User"), "message": message, "created_at": now()}
    db().order_messages.insert_one(row)
    notify(recipient_id, "order_message", sender=row["sender_name"], order_no=o["order_no"], order_id=oid)
    return jsonify(out(row)), 201


@bp.post("/orders/<oid>/returns")
@auth(roles=("customer",))
def request_return(oid):
    o = my_order(oid)
    if o["buyer_id"] != g.user["_id"]:
        raise ApiError(404, "not_found", "Order not found.")
    delivered_at = o.get("delivery", {}).get("delivered_at")
    if o.get("type") != "retail" or o["status"] != "delivered" or not delivered_at:
        raise ApiError(409, "bad_state", "Only delivered retail orders can be returned.")
    if delivered_at < ago(days=7):
        raise ApiError(409, "return_window_closed", "Return requests must be submitted within 7 days of delivery.")
    if o.get("return_request"):
        raise ApiError(409, "return_exists", "A return request has already been submitted for this order.")
    d = body()
    photo = d.get("photo_url")
    if photo and not owned_image(photo, g.user["_id"]):
        raise ApiError(422, "validation_error", "photo_url: upload the evidence photo first", {"photo_url": "invalid"})
    request_data = {"status": "requested", "reason": text(d, "reason", max=500), "photo_url": photo,
                    "requested_at": now(), "buyer_id": g.user["_id"]}
    result = db().orders.update_one({"_id": oid, "status": "delivered", "return_request": {"$exists": False}},
                                    {"$set": {"return_request": request_data, "updated_at": now()}})
    if not result.modified_count:
        raise ApiError(409, "return_exists", "A return request has already been submitted for this order.")
    audit("order.return_requested", "order", oid, after={"status": "requested"}, note=request_data["reason"])
    notify(o["vendor_id"], "return_update", order_no=o["order_no"], status="requested", order_id=oid)
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user)), 201


@bp.post("/vendor/orders/<oid>/return")
@auth(**VENDOR)
def review_return(oid):
    o, d = vendor_order(oid), body()
    request_data = o.get("return_request")
    if o["status"] != "delivered" or not request_data or request_data["status"] != "requested":
        raise ApiError(409, "bad_state", "There is no return request awaiting review.")
    decision = text(d, "decision", choices=("approve", "reject"))
    note = text(d, "note", required=False, max=300)
    status = "approved" if decision == "approve" else "rejected"
    updated = {**request_data, "status": status, "seller_note": note, "reviewed_at": now()}
    result = db().orders.update_one({"_id": oid, "status": "delivered", "return_request.status": "requested"},
                                    {"$set": {"return_request": updated, "updated_at": now()}})
    if not result.modified_count:
        raise ApiError(409, "conflict", "This return request was just reviewed.")
    audit("order.return_" + status, "order", oid, after={"status": status}, note=note)
    notify(o["buyer_id"], "return_update", order_no=o["order_no"], status=status, order_id=oid)
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))


@bp.post("/vendor/orders/<oid>/return/receive")
@auth(**VENDOR)
def receive_return(oid):
    o = vendor_order(oid)
    request_data = o.get("return_request")
    if o["status"] != "delivered" or not request_data or request_data["status"] != "approved":
        raise ApiError(409, "bad_state", "Only an approved return can be marked received.")
    pay = None
    if o["payment"]["method"] == "online":
        pay = db().payments.find_one({"_id": o["payment"].get("ref")})
        if not pay or o["payment"]["status"] != "paid":
            raise ApiError(409, "bad_state", "The online payment cannot be refunded in its current state.")
    received = {**request_data, "status": "received", "received_at": now()}
    updated = set_status(o, "returned", "Seller received the approved customer return",
                         {"return_request": received, "delivery": {**o["delivery"], "status": "returned"}})
    for item in o["items"]:
        release(item["product_id"], item["quantity"], o)
    if o["payment"]["method"] == "online":
        refund_id = "rfnd_" + uid()[:14]
        db().payments.update_one({"_id": pay["_id"]}, {"$push": {"refunds": {
            "id": refund_id, "order_id": oid, "amount": o["total"], "reason": "Seller-approved customer return",
            "status": "requested", "at": now(), "by": g.user["_id"]}}})
        db().orders.update_one({"_id": oid}, {"$set": {"payment.status": "refund_pending", "return_request.refund_id": refund_id,
                                                       "updated_at": now()}})
        audit("payment.refund_requested", "order", oid, after={"refund_id": refund_id, "amount": o["total"]},
              note="Seller-approved customer return")
    else:
        ticket_user = db().users.find_one({"_id": o["buyer_id"]})
        create_ticket(ticket_user, "support", f"COD return refund for {o['order_no']}",
                      "The seller received your return. Contact support to arrange your cash-on-delivery refund.",
                      order_id=oid, auto=True)
        db().orders.update_one({"_id": oid}, {"$set": {"return_request.status": "received_support_required"}})
    notify(o["buyer_id"], "return_update", order_no=o["order_no"], status="received", order_id=oid)
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))


@bp.post("/orders/<oid>/cancel")
@auth(roles=("customer", "dealer"))
def buyer_cancel(oid):
    o = my_order(oid)
    if o["buyer_id"] != g.user["_id"]: raise ApiError(404, "not_found", "Order not found.")
    reason = text(body(), "reason", required=False, max=200, default="Cancelled by buyer")
    return jsonify(order_view(cancel_order(o, reason, ("pending_payment", "confirmed")), g.user))


# ---------- vendor fulfilment ----------
def vendor_order(oid):
    o = db().orders.find_one({"_id": oid, "vendor_id": g.user["_id"]})
    if not o: raise ApiError(404, "not_found", "Order not found.")
    return o


@bp.get("/vendor/orders")
@auth(**VENDOR)
def vendor_orders():
    q = {"vendor_id": g.user["_id"], "status": {"$ne": "pending_payment"}} if not request.args.get("status") else \
        {"vendor_id": g.user["_id"], "status": request.args["status"]}
    if request.args.get("type"): q["type"] = request.args["type"]
    return jsonify(paged(db().orders, q, [("created_at", -1)], lambda o: order_view(o, g.user)))


@bp.post("/vendor/orders/<oid>/status")
@auth(**VENDOR)
def vendor_status(oid):
    o, new = vendor_order(oid), text(body(), "status", choices=("preparing", "ready_for_pickup"))
    if new not in VENDOR_NEXT.get(o["status"], []):
        raise ApiError(409, "bad_state", f"Cannot move an order from {o['status']} to {new}.")
    delivery = dict(o["delivery"])
    extra = {}
    note = "Seller started preparing" if new == "preparing" else "Packed and ready for pickup"
    if new == "ready_for_pickup":
        delivery["expected_delivery_at"] = later(3)
        extra["delivery"] = delivery
    updated = set_status(o, new, note, extra)
    if new == "ready_for_pickup":
        updated = offer_nearest_partner(updated)
    return jsonify(order_view(updated, g.user))


@bp.post("/vendor/orders/<oid>/cancel")
@auth(**VENDOR)
def vendor_cancel(oid):
    o = vendor_order(oid)
    return jsonify(order_view(cancel_order(o, text(body(), "reason", max=200), ("confirmed", "preparing")), g.user))


@bp.post("/vendor/orders/<oid>/credit")
@auth(**VENDOR)
def vendor_credit(oid):
    o, d = vendor_order(oid), body()
    if o["status"] != "pending_payment" or o["payment"]["status"] != "credit_pending":
        raise ApiError(409, "bad_state", "No credit request is waiting on this order.")
    if text(d, "decision", choices=("accept", "reject")) == "reject":
        return jsonify(order_view(cancel_order(o, text(d, "reason", required=False, max=200, default="Credit terms declined")), g.user))
    days = number(d, "credit_days", min=1, max=90, integer=True)
    pay = dict(o["payment"], status="on_credit", credit_days=days, due_date=later(days))
    o2 = set_status(o, "confirmed", f"Credit terms accepted: {days} days", {"payment": pay})
    notify(o["buyer_id"], "credit_decision", order_no=o["order_no"], decision="accepted", order_id=o["_id"])
    return jsonify(order_view(o2, g.user))


@bp.post("/vendor/orders/<oid>/credit-paid")
@auth(**VENDOR)
def vendor_credit_paid(oid):
    o = vendor_order(oid)
    if o["payment"]["status"] != "on_credit": raise ApiError(409, "bad_state", "This order is not on credit terms.")
    pay = dict(o["payment"], status="credit_settled", paid_at=now())
    r = db().orders.update_one({"_id": oid, "payment.status": "on_credit"}, {"$set": {"payment": pay, "updated_at": now()},
                               "$push": {"history": {"status": o["status"], "at": now(), "by": g.user["_id"], "note": "Credit payment received"}}})
    if not r.modified_count: raise ApiError(409, "conflict", "This order was just updated. Reload and try again.")
    audit("payment.credit_settled", "order", oid, before={"status": "on_credit"}, after={"status": "credit_settled"})
    notify(o["buyer_id"], "credit_paid", order_no=o["order_no"], order_id=oid)
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))


# ---------- delivery partner ----------
DP = dict(roles=("delivery_partner",), approved=True)


@bp.get("/delivery/jobs")
@auth(**DP)
def jobs():
    done = request.args.get("scope") == "history"
    if done:
        q = {"delivery.partner_id": g.user["_id"], "status": {"$in": ["delivered", "delivery_failed"]}}
    else:
        q = {"$or": [
            {"delivery.partner_id": g.user["_id"], "status": {"$in": ["confirmed", "preparing", "ready_for_pickup", "in_transit"]}},
            {"status": "ready_for_pickup", "delivery.status": "offered", "delivery.offered_partner_id": g.user["_id"]},
        ]}
    return jsonify(paged(db().orders, q, [("updated_at", -1)], lambda o: order_view(o, g.user)))


@bp.post("/delivery/location")
@rate_limit("delivery_availability_location", 120)
@auth(**DP)
def delivery_availability_location():
    d = body()
    previous = g.user.get("delivery_location") or {}
    district = text(d, "district", required=False, max=60, default=previous.get("district"))
    latitude = coordinate(d, "latitude", -90, 90, required=False)
    longitude = coordinate(d, "longitude", -180, 180, required=False)
    if (latitude is None) != (longitude is None):
        raise ApiError(422, "validation_error", "Provide both GPS coordinates or neither.", {"location": "incomplete"})
    if latitude is None and not district:
        raise ApiError(422, "validation_error", "Share GPS or enter a service district.", {"location": "required"})
    location = {"updated_at": now()}
    if latitude is not None:
        location.update(latitude=latitude, longitude=longitude)
    if district:
        location["district"] = district
    db().users.update_one({"_id": g.user["_id"], "role": "delivery_partner"},
                          {"$set": {"delivery_location": location, "updated_at": now()}})
    return jsonify({"sharing": latitude is not None, "updated_at": location["updated_at"]})


@bp.get("/delivery/location")
@auth(**DP)
def delivery_availability_status():
    location = g.user.get("delivery_location") or {}
    return jsonify({"sharing": bool(location.get("latitude") is not None and location.get("longitude") is not None
                                  and location.get("updated_at") and location["updated_at"] >= ago(minutes=30)),
                    "updated_at": location.get("updated_at"), "district": location.get("district")})


@bp.delete("/delivery/location")
@auth(**DP)
def stop_delivery_availability_location():
    db().users.update_one({"_id": g.user["_id"]}, {"$unset": {"delivery_location": ""}, "$set": {"updated_at": now()}})
    return jsonify({"sharing": False})


@bp.post("/delivery/jobs/<oid>/tracking")
@rate_limit("delivery_tracking", 120)
@auth(**DP)
def delivery_tracking(oid):
    o = db().orders.find_one({"_id": oid, "delivery.partner_id": g.user["_id"]})
    if not o:
        raise ApiError(404, "not_found", "Delivery job not found.")
    if o["status"] != "in_transit" or o["delivery"]["status"] not in ("picked_up", "in_transit", "attempted"):
        raise ApiError(409, "bad_state", "Live tracking is available after pickup.")
    d = body()
    location = {"latitude": coordinate(d, "latitude", -90, 90), "longitude": coordinate(d, "longitude", -180, 180)}
    accuracy = number(d, "accuracy_m", required=False, min=0, max=100000)
    if accuracy is not None:
        location["accuracy_m"] = accuracy
    fields = {"delivery.location": location, "delivery.location_updated_at": now(), "updated_at": now()}
    if d.get("eta_minutes") is not None:
        minutes = number(d, "eta_minutes", min=1, max=1440, integer=True)
        fields["delivery.eta_at"] = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    r = db().orders.update_one({"_id": oid, "delivery.partner_id": g.user["_id"], "status": "in_transit"}, {"$set": fields})
    if not r.modified_count:
        raise ApiError(409, "conflict", "This delivery just changed. Reload and try again.")
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))


@bp.post("/delivery/jobs/<oid>/update")
@auth(**DP)
def job_update(oid):
    o = db().orders.find_one({"_id": oid})
    if not o: raise ApiError(404, "not_found", "Delivery job not found.")
    d, ds, act = body(), o["delivery"]["status"], None
    act = text(d, "action", choices=("accept", "decline", "pickup", "attempt", "in_transit", "deliver", "fail"))
    available = o["status"] == "ready_for_pickup" and ds == "offered" and o["delivery"].get("offered_partner_id") == g.user["_id"]
    if act == "accept":
        if available:
            dl = dict(o["delivery"], status="accepted", partner_id=g.user["_id"], assigned_at=now())
            dl.pop("offered_partner_id", None)
            match = {"_id": oid, "status": "ready_for_pickup", "delivery.status": ds}
            match["delivery.offered_partner_id"] = g.user["_id"]
            result = db().orders.update_one(match, {"$set": {"delivery": dl, "updated_at": now()},
                "$push": {"history": {"status": o["status"], "at": now(), "by": g.user["_id"], "note": "Delivery accepted"}}})
            if not result.modified_count:
                raise ApiError(409, "conflict", "Another delivery partner accepted this order. Refresh to see available jobs.")
            audit("delivery.accept", "order", oid, after={"partner_id": g.user["_id"]})
            audit("delivery.assign", "order", oid, after={"partner_id": g.user["_id"]})
            for who in {o["buyer_id"], o["vendor_id"]}:
                notify(who, "delivery_update", order_no=o["order_no"], status="accepted", order_id=oid)
            return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))
        if o["delivery"].get("partner_id") != g.user["_id"] or ds != "assigned":
            raise ApiError(404, "not_found", "Delivery job not found.")
    elif act == "decline" and ds == "offered" and o["delivery"].get("offered_partner_id") == g.user["_id"]:
        declined = list(o["delivery"].get("declined_partner_ids", []))
        if g.user["_id"] not in declined:
            declined.append(g.user["_id"])
        dl = dict(o["delivery"], status="unassigned", declined_partner_ids=declined)
        dl.pop("offered_partner_id", None)
        result = db().orders.update_one({"_id": oid, "delivery.status": "offered",
                                         "delivery.offered_partner_id": g.user["_id"]},
                                        {"$set": {"delivery": dl, "updated_at": now()}})
        if not result.modified_count:
            raise ApiError(409, "conflict", "This offer just changed. Refresh and try again.")
        audit("delivery.decline", "order", oid, note=text(d, "reason", required=False, max=200))
        updated = offer_nearest_partner(db().orders.find_one({"_id": oid}))
        return jsonify(order_view(updated, g.user))
    elif o["delivery"].get("partner_id") != g.user["_id"]:
        raise ApiError(404, "not_found", "Delivery job not found.")
    flow = {"accept": ("assigned",), "decline": ("assigned", "accepted"), "pickup": ("accepted",),
            "attempt": ("picked_up", "in_transit", "attempted"), "in_transit": ("picked_up", "attempted"),
            "deliver": ("in_transit", "attempted"), "fail": ("picked_up", "in_transit", "attempted")}
    if ds not in flow[act] or o["status"] not in ("ready_for_pickup", "in_transit"):
        raise ApiError(409, "bad_state", f"Cannot {act} a delivery that is {ds}.")
    dl = dict(o["delivery"])
    if act == "accept": dl["status"] = "accepted"; return jsonify(order_view(_save_delivery(o, dl, "Delivery accepted"), g.user))
    if act == "decline":
        declined = list(o["delivery"].get("declined_partner_ids", []))
        if g.user["_id"] not in declined:
            declined.append(g.user["_id"])
        dl.update(status="unassigned", partner_id=None, declined_partner_ids=declined)
        dl.pop("offered_partner_id", None)
        result = db().orders.update_one({"_id": oid, "delivery.partner_id": g.user["_id"], "delivery.status": ds},
                                        {"$set": {"delivery": dl, "updated_at": now()}})
        if not result.modified_count:
            raise ApiError(409, "conflict", "This delivery just changed. Refresh and try again.")
        audit("delivery.decline", "order", oid, note=text(d, "reason", required=False, max=200))
        updated = offer_nearest_partner(db().orders.find_one({"_id": oid}))
        return jsonify(order_view(updated, g.user))
    if act == "pickup":
        dl["status"] = "picked_up"
        return jsonify(order_view(set_status(o, "in_transit", "Picked up", {"delivery": dl}), g.user))
    if act == "in_transit":
        dl["status"] = "in_transit"
        return jsonify(order_view(_save_delivery(o, dl, "In transit"), g.user))
    if act == "attempt":  # customer not available; the partner can try again or fail the delivery
        dl.update(status="attempted", attempts=dl.get("attempts", 0) + 1)
        why = text(d, "reason", required=False, max=200) or "Customer not available"
        return jsonify(order_view(_save_delivery(o, dl, f"Attempt {dl['attempts']}: {why}"), g.user))
    proof = d.get("proof_url")
    if proof:
        pid = proof.split("/")[-1].split(".")[0]
        if not db().files.find_one({"_id": pid, "owner_id": g.user["_id"], "kind": "image"}):
            raise ApiError(422, "validation_error", "proof_url: upload the proof photo first", {"proof_url": "invalid"})
    if act == "fail":
        dl.update(status="failed", failure_reason=text(d, "reason", max=200), proof_url=proof)
        return jsonify(order_view(set_status(o, "delivery_failed", dl["failure_reason"], {"delivery": dl}), g.user))
    if o["type"] == "wholesale" and not proof:
        raise ApiError(422, "proof_required", "Upload a proof-of-delivery photo for wholesale orders.")
    if o["type"] == "retail" and not proof and str(d.get("otp", "")) != o["delivery_otp"]:
        raise ApiError(422, "proof_required", "Enter the customer's delivery code or upload a proof photo.")
    dl.update(status="delivered", delivered_at=now(), proof_url=proof)
    extra = {"delivery": dl}
    if o["payment"]["method"] == "cash_on_delivery":
        if d.get("cash_collected") is not True:
            raise ApiError(422, "cash_confirmation_required", "Confirm that cash was collected before completing this COD delivery.")
        extra["payment"] = dict(o["payment"], status="paid", paid_at=now())
    completed = set_status(o, "delivered", "Delivered", extra)
    if o["payment"]["method"] == "cash_on_delivery":
        audit("payment.cod_collected", "order", oid, before={"status": "cod_pending"}, after={"status": "paid", "amount": o["total"]})
        notify(o["buyer_id"], "payment_confirmed", order_no=o["order_no"], order_id=oid)
        notify(o["vendor_id"], "payment_confirmed", order_no=o["order_no"], order_id=oid)
    return jsonify(order_view(completed, g.user))


def _save_delivery(o, dl, note):
    db().orders.update_one({"_id": o["_id"]}, {"$set": {"delivery": dl, "updated_at": now()},
                           "$push": {"history": {"status": o["status"], "at": now(), "by": g.user["_id"], "note": note}}})
    audit("delivery." + dl["status"], "order", o["_id"], note=note)
    for who in {o["buyer_id"], o["vendor_id"]}:
        notify(who, "delivery_update", order_no=o["order_no"], status=dl["status"].replace("_", " "), order_id=o["_id"])
    return db().orders.find_one({"_id": o["_id"]})


# ---------- dealer receives wholesale goods -> inventory ----------
@bp.post("/dealer/orders/<oid>/receive")
@auth(roles=("dealer",), approved=True)
def receive(oid):
    o = db().orders.find_one({"_id": oid, "buyer_id": g.user["_id"], "type": "wholesale"})
    if not o: raise ApiError(404, "not_found", "Order not found.")
    if o["status"] != "delivered" or o["received"]:
        raise ApiError(409, "bad_state", "Only delivered orders that are not yet recorded can be received.")
    item, d = o["items"][0], body()
    qty = number(d, "received_qty", min=0, max=item["quantity"], integer=True)
    proof = d.get("proof_url")
    if proof is not None and not owned_image(proof, g.user["_id"]):
        raise ApiError(422, "validation_error", "proof_url: upload the proof photo first", {"proof_url": "invalid"})
    short = qty < item["quantity"]
    r = db().orders.update_one({"_id": oid, "received": None}, {"$set": {"received": {
        "qty": qty, "ordered": item["quantity"], "short": short, "at": now(), "note": text(d, "note", required=False, max=300), "proof_url": proof}}})
    if not r.modified_count: raise ApiError(409, "bad_state", "Already recorded.")
    src = db().products.find_one({"_id": item["product_id"]})
    inv = None
    if qty > 0:
        inv = {"_id": uid(), "dealer_id": g.user["_id"], "order_id": oid, "source_product_id": item["product_id"], "seller_id": o["vendor_id"],
               "name": item["name"], "unit": item["unit"], "category": src["category"], "origin": src["origin"], "unit_cost": item["unit_price"],
               "received_qty": qty, "available": qty, "listed": 0, "created_at": now()}
        db().inventory.insert_one(inv)
        log_move(g.user["_id"], "received", qty, inventory_id=inv["_id"], reason="Received bulk order " + o["order_no"], evidence_url=proof, order_id=oid)
    audit("inventory.receive", "order", oid, after={"received_qty": qty, "ordered": item["quantity"]})
    notify(o["vendor_id"], "stock_received", order_no=o["order_no"], qty=qty, unit=item["unit"], order_id=oid)
    if qty < item["quantity"]:
        create_ticket(g.user, "dispute", f"Short delivery on {o['order_no']}", f"Ordered {item['quantity']}, received {qty}.", order_id=oid, auto=True)
    return jsonify({"received_qty": qty, "inventory": out(inv)}), 201
