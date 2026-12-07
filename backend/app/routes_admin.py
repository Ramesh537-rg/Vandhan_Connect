"""Admin moderation, applications, orders/refunds/assignment, tickets, system-admin controls."""
import re, os, time, hashlib, json
from datetime import datetime
from urllib import request as urlreq, parse as urlparse
from flask import Blueprint, request, g, jsonify, current_app
from .core import *
from .core import DEFAULT_TEMPLATES, notify, hash_password, LANGUAGES
from .routes_auth import public_user, check_password
from .routes_catalog import private_product, vendor_map
from .routes_orders import order_view, set_status, cancel_order, expire_unpaid, settle_refund, return_to_seller, credit_outstanding, offer_nearest_partner, _mock_only

bp = Blueprint("admin", __name__, url_prefix="/api")
ADMIN = dict(roles=STAFF)
SYS = dict(roles=("system_admin",))


def _user(uid_):
    u = db().users.find_one({"_id": uid_})
    if not u: raise ApiError(404, "not_found", "User not found.")
    return u


def _guard_staff_target(u):
    if u["role"] in STAFF and g.user["role"] != "system_admin":
        raise ApiError(403, "forbidden", "Only a system admin can manage admin accounts.")


def pause_vendor_listings(vid, reason):
    db().products.update_many({"vendor_id": vid, "status": {"$in": ["active", "out_of_stock", "pending_review"]}},
                              {"$set": {"status": "paused", "paused_by_admin": True, "updated_at": now()}})
    audit("vendor.listings_paused", "user", vid, note=reason)


# ---------- dashboard ----------
@bp.get("/admin/dashboard")
@auth(**ADMIN)
def dashboard():
    def count(coll, q): return db()[coll].count_documents(q)
    by = lambda coll, f: {r["_id"]: r["n"] for r in db()[coll].aggregate([{"$group": {"_id": "$" + f, "n": {"$sum": 1}}}])}
    paid = [p for p in db().payments.find({"status": "paid"})]
    cod_paid = list(db().orders.find({"payment.method": "cash_on_delivery", "payment.status": "paid"}, {"total": 1}))
    pending_partners = list(db().users.find({"role": "delivery_partner", "status": "pending_verification"}, {"_id": 1}))
    pending_partner_ids = [u["_id"] for u in pending_partners]
    partner_apps = count("applications", {"_id": {"$in": pending_partner_ids}, "status": {"$in": ["submitted", "under_review"]}})
    legacy_pending_partners = len(pending_partners) - partner_apps
    return jsonify({"users_by_role": by("users", "role"), "users_by_status": by("users", "status"),
                    "pending_applications": count("applications", {"status": {"$in": ["submitted", "under_review"]}}) + legacy_pending_partners,
                    
                    "orders_by_status": by("orders", "status"), "paid_volume": round(sum(p["amount"] for p in paid) + sum(o["total"] for o in cod_paid), 2),
                    "refunds_pending": count("orders", {"payment.status": "refund_pending"}),
                    "open_tickets": count("tickets", {"status": {"$in": ["open", "in_progress"]}}),
                    "unassigned_deliveries": count("orders", {"status": "ready_for_pickup", "delivery.status": "unassigned"}),
                    "credit_outstanding": round(sum(o["total"] for o in db().orders.find({"payment.status": "on_credit"}, {"total": 1})), 2),
                    "credit_overdue": count("orders", {"payment.status": "on_credit", "payment.due_date": {"$lt": now()}})})


# ---------- users ----------
@bp.get("/admin/users")
@auth(**ADMIN)
def users():
    q, a = {}, request.args
    if a.get("role"): q["role"] = a["role"]
    if a.get("status"): q["status"] = a["status"]
    if a.get("q"): q["$or"] = [{"name": {"$regex": re.escape(a["q"][:60]), "$options": "i"}}, {"email": {"$regex": re.escape(a["q"][:60]), "$options": "i"}}]
    return jsonify(paged(db().users, q, [("created_at", -1)], public_user))


@bp.post("/admin/users/<uid_>/status")
@auth(**ADMIN)
def user_status(uid_):
    d, u = body(), _user(uid_)
    _guard_staff_target(u)
    if u["_id"] == g.user["_id"]: raise ApiError(409, "bad_state", "You cannot change your own status.")
    new, reason = text(d, "status", choices=("active", "suspended", "rejected", "closed")), text(d, "reason", required=(d.get("status") != "active"), max=300)
    if new == "active" and u["role"] in ("seller", "dealer"):
        a = db().applications.find_one({"_id": u["_id"]})
        if not a or a["status"] != "approved":
            raise ApiError(409, "bad_state", "Approve the seller/dealer application instead.")
    db().users.update_one({"_id": uid_}, {"$set": {"status": new, "status_reason": reason, "updated_at": now()}, "$inc": {"token_version": 1 if new != "active" else 0}})
    if new in ("suspended", "closed", "rejected") and u["role"] in ("seller", "dealer"):
        pause_vendor_listings(uid_, reason)
        db().applications.update_one({"_id": uid_, "status": "approved"}, {"$set": {"status": "suspended"}})
    if new == "active" and u["role"] in ("seller", "dealer"):
        db().applications.update_one({"_id": uid_, "status": "suspended"}, {"$set": {"status": "approved"}})
    audit("user.status", "user", uid_, before={"status": u["status"]}, after={"status": new}, note=reason)
    return jsonify(public_user(_user(uid_)))


@bp.post("/admin/users/<uid_>/credit-limit")
@auth(**ADMIN)
def set_credit_limit(uid_):
    """Credit terms are an explicit, admin-approved feature: a dealer can only use them within this limit."""
    u, d = _user(uid_), body()
    if u["role"] != "dealer": raise ApiError(409, "bad_state", "Credit limits apply to dealers only.")
    limit = number(d, "limit", min=0, max=10000000)
    db().users.update_one({"_id": uid_}, {"$set": {"credit_limit": limit, "updated_at": now()}})
    audit("user.credit_limit", "user", uid_, before={"credit_limit": u.get("credit_limit", 0)}, after={"credit_limit": limit}, note=text(d, "note", required=False, max=200))
    return jsonify({"id": uid_, "credit_limit": limit, "outstanding": credit_outstanding(uid_)})


@bp.post("/admin/users/<uid_>/approve")
@auth(**ADMIN)
def approve_partner(uid_):
    u = _user(uid_)
    if u["role"] != "delivery_partner" or u["status"] != "pending_verification":
        raise ApiError(409, "bad_state", "Only pending delivery partners are approved here.")
    db().users.update_one({"_id": uid_}, {"$set": {"status": "active", "updated_at": now()}})
    db().applications.update_one({"_id": uid_, "status": {"$in": ["submitted", "under_review"]}},
                                 {"$set": {"status": "approved", "updated_at": now()},
                                  "$push": {"history": {"status": "approved", "at": now(), "by": g.user["_id"], "note": None}}})
    audit("user.approve", "user", uid_, before={"status": u["status"]}, after={"status": "active"})
    return jsonify(public_user(_user(uid_)))


# ---------- seller / dealer applications ----------
@bp.get("/admin/applications")
@auth(**ADMIN)
def applications():
    status = request.args.get("status")
    q = {"status": status} if status else {}
    def m(a):
        u = db().users.find_one({"_id": a["user_id"]})
        return {**out(a), "user": {"name": u["name"], "email": u["email"], "phone": u["phone"]}}
    try:
        page = max(int(request.args.get("page", 1)), 1)
        per = min(max(int(request.args.get("per_page", 20)), 1), 50)
    except ValueError:
        raise ApiError(422, "validation_error", "page and per_page must be numbers")
    limit = page * per
    app_total = db().applications.count_documents(q)
    rows = list(db().applications.find(q).sort("updated_at", -1).limit(limit))
    legacy_total = 0
    if status in (None, "submitted"):
        known_ids = [a["_id"] for a in db().applications.find({"role": "delivery_partner"}, {"_id": 1})]
        legacy_query = {"role": "delivery_partner", "status": "pending_verification", "_id": {"$nin": known_ids}}
        legacy_total = db().users.count_documents(legacy_query)
        for u in db().users.find(legacy_query).sort("updated_at", -1).limit(limit):
            rows.append({"_id": u["_id"], "user_id": u["_id"], "role": "delivery_partner", "status": "submitted",
                         "profile": {}, "history": [], "legacy": True,
                         "created_at": u["created_at"], "updated_at": u["updated_at"]})
    rows.sort(key=lambda a: a.get("updated_at", ""), reverse=True)
    total = app_total + legacy_total
    start = (page - 1) * per
    return jsonify({"items": [m(a) for a in rows[start:start + per]], "page": page, "per_page": per,
                    "total": total, "pages": (total + per - 1) // per})


def _review(uid_, allowed, new, note=None, user_status=None):
    a = db().applications.find_one({"_id": uid_})
    if not a: raise ApiError(404, "not_found", "Application not found.")
    if a["status"] not in allowed: raise ApiError(409, "bad_state", f"Application is {a['status']}; cannot move to {new}.")
    db().applications.update_one({"_id": uid_}, {"$set": {"status": new, "updated_at": now(), "decision_note": note},
                                 "$push": {"history": {"status": new, "at": now(), "by": g.user["_id"], "note": note}}})
    if user_status:
        db().users.update_one({"_id": uid_}, {"$set": {"status": user_status, "updated_at": now()}})
    audit(f"application.{new}", "application", uid_, before={"status": a["status"]}, after={"status": new}, note=note)
    notify(uid_, "application_decision", role=a["role"].replace("_", " "), decision=new.replace("_", " "))
    return jsonify(out(db().applications.find_one({"_id": uid_})))


@bp.post("/admin/applications/<uid_>/review")
@auth(**ADMIN)
def app_review(uid_): return _review(uid_, ("submitted",), "under_review")


@bp.post("/admin/applications/<uid_>/approve")
@auth(**ADMIN)
def app_approve(uid_): return _review(uid_, ("submitted", "under_review"), "approved", text(body(), "note", required=False, max=300), "active")


@bp.post("/admin/applications/<uid_>/reject")
@auth(**ADMIN)
def app_reject(uid_):
    a = db().applications.find_one({"_id": uid_})
    if not a: raise ApiError(404, "not_found", "Application not found.")
    return _review(uid_, ("submitted", "under_review"), "rejected", text(body(), "reason", max=300),
                   "rejected" if a["role"] == "delivery_partner" else None)


@bp.post("/admin/applications/<uid_>/suspend")
@auth(**ADMIN)
def app_suspend(uid_):
    r = _review(uid_, ("approved",), "suspended", text(body(), "reason", max=300), "suspended")
    pause_vendor_listings(uid_, "Application suspended")
    return r


# ---------- listing moderation ----------
@bp.get("/admin/listings")
@auth(**ADMIN)
def listings():
    q = {"status": request.args.get("status", "active")}
    def row(p):  # moderators see who is selling and whether it is a source listing or a dealer resale
        v = vendor_map([p["vendor_id"]]).get(p["vendor_id"], {})
        return {**private_product(p), "vendor": {"id": p["vendor_id"], "name": v.get("name"), "role": p["vendor_role"], "district": v.get("district")}}
    return jsonify(paged(db().products, q, [("updated_at", 1)], row))


def _listing(pid):
    p = db().products.find_one({"_id": pid})
    if not p: raise ApiError(404, "not_found", "Listing not found.")
    return p


@bp.get("/admin/listings/<pid>/history")
@auth(**ADMIN)
def list_history(pid):
    """Every moderation and seller action on one listing, oldest first."""
    _listing(pid)
    rows = db().audit.find({"entity": "product", "entity_id": pid}).sort("at", 1)
    return jsonify({"items": [{"at": a["at"], "action": a["action"], "actor_role": a["actor_role"], "before": a.get("before"), "after": a.get("after"), "note": a.get("note")} for a in rows]})


@bp.post("/admin/listings/<pid>/pause")
@auth(**ADMIN)
def list_pause(pid):
    p, reason = _listing(pid), text(body(), "reason", max=300)
    if p["status"] not in ("active", "out_of_stock"): raise ApiError(409, "bad_state", "Only live listings can be paused.")
    db().products.update_one({"_id": pid}, {"$set": {"status": "paused", "paused_by_admin": True, "updated_at": now()}})
    audit("listing.pause", "product", pid, before={"status": p["status"]}, after={"status": "paused"}, note=reason)
    return jsonify(private_product(_listing(pid)))


@bp.post("/admin/listings/<pid>/wholesale-exception")
@auth(**ADMIN)
def list_wholesale_exception(pid):
    """Lets a dealer-facing wholesale price go above retail for this listing. Recorded with the admin who approved it."""
    p, reason = _listing(pid), text(body(), "reason", max=300)
    if not p.get("wholesale_enabled"): raise ApiError(409, "bad_state", "This listing has no wholesale price.")
    exc = {"reason": reason, "approved_by": g.user["_id"], "at": now()}
    db().products.update_one({"_id": pid}, {"$set": {"wholesale_exception": exc, "updated_at": now()}})
    audit("listing.wholesale_exception", "product", pid, before=p.get("wholesale_exception"), after=exc, note=reason)
    return jsonify(private_product(_listing(pid)))


@bp.post("/admin/listings/<pid>/verification")
@auth(**ADMIN)
def list_verify(pid):
    """A product is shown as verified only when evidence is recorded here."""
    p, d = _listing(pid), body()
    status = text(d, "status", choices=("verified", "unverified"))
    ev = []
    if status == "verified":
        raw = d.get("evidence")
        if not isinstance(raw, list) or not raw:
            raise ApiError(422, "evidence_required", "Record at least one piece of evidence to verify a listing.")
        ev = [{"type": text(e, "type", max=60), "reference": text(e, "reference", max=200), "note": text(e, "note", required=False, max=200)} for e in raw[:10]]
    db().products.update_one({"_id": pid}, {"$set": {"verification": {"status": status, "evidence": ev, "by": g.user["_id"], "at": now()}}})
    audit("listing.verification", "product", pid, before={"status": p["verification"]["status"]}, after={"status": status}, note=text(d, "note", required=False, max=200))
    return jsonify(private_product(_listing(pid)))


# ---------- orders: oversight, assignment, refunds ----------
@bp.get("/admin/orders")
@auth(**ADMIN)
def admin_orders():
    q, a = {}, request.args
    for k in ("status", "type"):
        if a.get(k): q[k] = a[k]
    if a.get("refund") == "pending": q["payment.status"] = "refund_pending"
    return jsonify(paged(db().orders, q, [("created_at", -1)], lambda o: order_view(o, g.user)))


@bp.get("/admin/delivery-partners")
@auth(**ADMIN)
def partners():
    rows = []
    for u in db().users.find({"role": "delivery_partner"}):
        rows.append({**public_user(u), "open_jobs": db().orders.count_documents({
            "status": {"$in": ["confirmed", "preparing", "ready_for_pickup", "in_transit"]},
            "$or": [{"delivery.partner_id": u["_id"]}, {"delivery.offered_partner_id": u["_id"]}],
        })})
    return jsonify({"items": rows})


@bp.post("/admin/orders/<oid>/assign")
@auth(**ADMIN)
def assign(oid):
    o, d = db().orders.find_one({"_id": oid}), body()
    if not o: raise ApiError(404, "not_found", "Order not found.")
    if o["status"] not in ("ready_for_pickup", "delivery_failed") or o["delivery"]["status"] not in ("unassigned", "offered", "failed"):
        raise ApiError(409, "bad_state", "Only orders ready for pickup without an active assignment can be assigned.")
    pid = d.get("partner_id")
    if pid:
        p = db().users.find_one({"_id": pid, "role": "delivery_partner", "status": "active"})
        if p and not is_approved(p):
            p = None
        if not p: raise ApiError(422, "validation_error", "partner_id: choose an active delivery partner", {"partner_id": "invalid"})

    if o["status"] == "delivery_failed":
        delivery = dict(o["delivery"], status="unassigned", partner_id=None)
        delivery.pop("offered_partner_id", None)
        o = set_status(o, "ready_for_pickup", "Reopened for another delivery attempt", {"delivery": delivery})
    else:
        if o["delivery"]["status"] != "unassigned":
            delivery = dict(o["delivery"], status="unassigned", partner_id=None)
            delivery.pop("offered_partner_id", None)
            result = db().orders.update_one({"_id": oid, "status": o["status"],
                                              "delivery.status": o["delivery"]["status"]},
                                             {"$set": {"delivery": delivery, "updated_at": now()}})
            if not result.modified_count:
                raise ApiError(409, "conflict", "This order was just updated. Reload and try again.")
            o = db().orders.find_one({"_id": oid})

    if pid:
        dl = dict(o["delivery"], status="offered", partner_id=None, offered_partner_id=p["_id"],
                  declined_partner_ids=[], location=None, location_updated_at=None, eta_at=None)
        result = db().orders.update_one({"_id": oid, "status": "ready_for_pickup", "delivery.status": "unassigned"},
                                        {"$set": {"delivery": dl, "updated_at": now()}})
        if not result.modified_count:
            raise ApiError(409, "conflict", "This order was just updated. Reload and try again.")
        audit("delivery.offer", "order", oid, after={"partner_id": p["_id"]})
        notify(p["_id"], "delivery_assigned", order_no=o["order_no"], order_id=oid)
    else:
        o = offer_nearest_partner(o)
        if o["delivery"].get("status") != "offered":
            raise ApiError(409, "no_partner", "No active delivery partners are available for this order.")
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))


@bp.post("/admin/orders/<oid>/cancel")
@auth(**ADMIN)
def admin_cancel(oid):
    o = db().orders.find_one({"_id": oid})
    if not o: raise ApiError(404, "not_found", "Order not found.")
    return jsonify(order_view(cancel_order(o, text(body(), "reason", max=200), ("pending_payment", "confirmed", "preparing", "ready_for_pickup", "delivery_failed")), g.user))


@bp.post("/admin/orders/<oid>/refund")
@auth(**ADMIN)
def refund(oid):
    """Records a refund request. The order is only marked refunded when the payment provider confirms it (refund.processed)."""
    o, d = db().orders.find_one({"_id": oid}), body()
    if not o: raise ApiError(404, "not_found", "Order not found.")
    if o["payment"]["status"] not in ("refund_pending", "paid") or o["payment"]["method"] != "online":
        raise ApiError(409, "bad_state", "This order has no paid online payment to refund.")
    amount = number(d, "amount", required=False, min=0.01, max=o["total"], default=o["total"])
    reason = text(d, "reason", max=300)
    if o["status"] not in ("cancelled", "delivered", "returned"):  # refunding a live order cancels it and frees the stock
        o = cancel_order(o, "Refunded: " + reason, ("pending_payment", "confirmed", "preparing", "ready_for_pickup", "delivery_failed"))
    rid = "rfnd_" + uid()[:14]
    db().payments.update_one({"_id": o["payment"]["ref"]}, {"$push": {"refunds": {"id": rid, "order_id": oid, "amount": amount, "reason": reason,
                                                                                  "status": "requested", "at": now(), "by": g.user["_id"]}}})
    db().orders.update_one({"_id": oid}, {"$set": {"payment.status": "refund_pending", "updated_at": now()},
                           "$push": {"history": {"status": o["status"], "at": now(), "by": g.user["_id"], "note": f"Refund {amount} requested"}}})
    audit("payment.refund_requested", "order", oid, after={"refund_id": rid, "amount": amount}, note=reason)
    return jsonify(order_view(db().orders.find_one({"_id": oid}), g.user))


@bp.post("/admin/refunds/<rid>/mock-confirm")
@auth(**ADMIN)
def mock_confirm_refund(rid):
    """Demo provider: stands in for the refund.processed webhook. Disabled unless PAYMENT_MODE=mock."""
    _mock_only()
    pay = db().payments.find_one({"refunds.id": rid})
    if not pay: raise ApiError(404, "not_found", "Unknown refund.")
    ok = request.args.get("result", "processed") == "processed"
    r = settle_refund(pay, rid, ok, "rfnd_gw_" + uid()[:12])
    return jsonify(r)


@bp.post("/admin/orders/<oid>/return")
@auth(**ADMIN)
def return_order(oid):
    o, d = db().orders.find_one({"_id": oid}), body()
    if not o: raise ApiError(404, "not_found", "Order not found.")
    return jsonify(order_view(return_to_seller(o, text(d, "reason", max=200, default="Undeliverable; returned to seller")), g.user))


@bp.get("/admin/reports")
@auth(**ADMIN)
def reports():
    """Part 3 section 9: sales, delivery, payment and stock summaries, computed from live records."""
    placed = list(db().orders.find({"status": {"$nin": ["pending_payment", "cancelled"]}}))
    cats = {p["_id"]: p.get("category") for p in db().products.find({}, {"category": 1})}
    by_type, by_seller, by_cat = {}, {}, {}
    for o in placed:
        t = by_type.setdefault(o["type"], {"count": 0, "total": 0.0})
        t["count"] += 1; t["total"] = round(t["total"] + o["total"], 2)
        s = by_seller.setdefault(o["vendor_id"], {"count": 0, "total": 0.0})
        s["count"] += 1; s["total"] = round(s["total"] + o["total"], 2)
        for i in o["items"]:
            c = cats.get(i["product_id"]) or "other"
            by_cat[c] = round(by_cat.get(c, 0) + i["line_total"], 2)
    names = vendor_map(list(by_seller))
    sellers = sorted(({"vendor_id": k, "name": names.get(k, {}).get("name"), **v} for k, v in by_seller.items()),
                     key=lambda x: x["total"], reverse=True)[:10]
    delivered = [o for o in placed if o["status"] == "delivered"]
    failed = [o for o in placed if o["status"] == "delivery_failed"]
    hours = [(datetime.strptime(o["delivery"]["delivered_at"], "%Y-%m-%dT%H:%M:%S.%fZ") -
              datetime.strptime(o["created_at"], "%Y-%m-%dT%H:%M:%S.%fZ")).total_seconds() / 3600
             for o in delivered if o["delivery"].get("delivered_at")]
    pays = list(db().payments.find({}, {"status": 1, "refunds": 1}))
    by_status = {}
    for p in pays: by_status[p["status"]] = by_status.get(p["status"], 0) + 1
    for o in db().orders.find({"payment.method": "cash_on_delivery"}, {"payment.status": 1}):
        state = o["payment"]["status"]
        by_status[state] = by_status.get(state, 0) + 1
    pct = settings()["commission_percent"]
    payouts = [{**x, "commission": round(x["total"] * pct / 100, 2), "net": round(x["total"] * (1 - pct / 100), 2)} for x in
               sorted(({"vendor_id": k, "name": names.get(k, {}).get("name"), **v} for k, v in by_seller.items()), key=lambda x: x["total"], reverse=True)]
    return jsonify({
        "sales": {"orders": len(placed), "gross": round(sum(o["total"] for o in placed), 2), "by_type": by_type,
                  "by_category": by_cat, "top_sellers": sellers},
        "payouts": {"commission_percent": pct, "by_seller": payouts[:50]},
        "credit": {"outstanding": round(sum(o["total"] for o in db().orders.find({"payment.status": "on_credit"}, {"total": 1})), 2),
                   "overdue_orders": db().orders.count_documents({"payment.status": "on_credit", "payment.due_date": {"$lt": now()}})},
        "delivery": {"delivered": len(delivered), "failed": len(failed),
                     "success_rate": round(len(delivered) / (len(delivered) + len(failed)) * 100, 1) if (delivered or failed) else None,
                     "avg_fulfilment_hours": round(sum(hours) / len(hours), 1) if hours else None},
        "payments": {"by_status": by_status, "refunded_total": round(sum(r["amount"] for p in pays for r in p.get("refunds", [])), 2)},
        "stock": {"low_or_out_listings": db().products.count_documents(
            {"status": "active", "stock": {"$lte": settings()["low_stock_threshold"]}})}})


@bp.post("/admin/maintenance/expire-unpaid")
@auth(**ADMIN)
def maintenance(): return jsonify({"cancelled": expire_unpaid()})


def _cloudinary_destroy(public_id):
    c = current_app.config
    cloud, key, secret = c.get("CLOUDINARY_CLOUD_NAME"), c.get("CLOUDINARY_API_KEY"), c.get("CLOUDINARY_API_SECRET")
    if not (cloud and key and secret): return False
    ts = int(time.time())
    sig = hashlib.sha1(f"public_id={public_id}&timestamp={ts}{secret}".encode()).hexdigest()
    data = urlparse.urlencode({"public_id": public_id, "timestamp": ts, "api_key": key, "signature": sig}).encode()
    try:
        with urlreq.urlopen(urlreq.Request(f"https://api.cloudinary.com/v1_1/{cloud}/image/destroy", data=data), timeout=10) as r:
            return json.load(r).get("result") in ("ok", "not found")
    except Exception:
        return False


@bp.post("/admin/maintenance/purge-orphan-images")
@auth(**ADMIN)
def purge_orphan_images():
    """Delete uploaded photos older than the retention period that no listing, order, delivery proof, receipt or stock record uses."""
    days = settings()["image_retention_days"]
    used = set()
    for p in db().products.find({"status": {"$ne": "archived"}}, {"photos": 1}): used.update(p.get("photos") or [])
    for o in db().orders.find({}, {"items.photo": 1, "delivery.proof_url": 1, "received.proof_url": 1}):
        used.update(i.get("photo") for i in o.get("items", []))
        used.add((o.get("delivery") or {}).get("proof_url")); used.add((o.get("received") or {}).get("proof_url"))
    for m in db().stock_movements.find({"evidence_url": {"$ne": None}}, {"evidence_url": 1}): used.add(m["evidence_url"])
    removed = failed = 0
    for f in db().files.find({"kind": "image", "created_at": {"$lt": ago(days=days)}}):
        url = f.get("url") or f"/api/uploads/{f['_id']}.{f['ext']}"
        if url in used: continue
        if f.get("provider") == "cloudinary":
            if not _cloudinary_destroy(f["public_id"]): failed += 1; continue
        else:
            try: os.remove(os.path.join(current_app.config["UPLOAD_DIR"], "public", f"{f['_id']}.{f['ext']}"))
            except FileNotFoundError: pass
        db().files.delete_one({"_id": f["_id"]}); removed += 1
    audit("maintenance.purge_images", "files", "images", after={"removed": removed, "failed": failed, "retention_days": days})
    return jsonify({"removed": removed, "failed": failed, "retention_days": days})


# ---------- tickets (support / report / dispute) ----------
@bp.post("/tickets")
@auth()
def open_ticket():
    d = body()
    pid, oid = text(d, "product_id", required=False), text(d, "order_id", required=False)
    if oid and not db().orders.find_one({"_id": oid, "$or": [{"buyer_id": g.user["_id"]}, {"vendor_id": g.user["_id"]}, {"delivery.partner_id": g.user["_id"]}]}):
        raise ApiError(404, "not_found", "Order not found.")
    t = create_ticket(g.user, text(d, "type", choices=("support", "report", "dispute")), text(d, "subject", min=3, max=120),
                      text(d, "message", min=5, max=1500), oid, pid)
    return jsonify(out(t)), 201


@bp.get("/tickets")
@auth()
def my_tickets(): return jsonify(paged(db().tickets, {"user_id": g.user["_id"]}, [("created_at", -1)], out))


@bp.get("/admin/tickets")
@auth(**ADMIN)
def admin_tickets():
    q = {"status": request.args["status"]} if request.args.get("status") else {"status": {"$in": ["open", "in_progress"]}}
    return jsonify(paged(db().tickets, q, [("created_at", 1)], out))


@bp.post("/admin/tickets/<tid>/resolve")
@auth(**ADMIN)
def resolve_ticket(tid):
    d, t = body(), db().tickets.find_one({"_id": tid})
    if not t: raise ApiError(404, "not_found", "Ticket not found.")
    new = text(d, "status", choices=("in_progress", "resolved", "rejected"))
    db().tickets.update_one({"_id": tid}, {"$set": {"status": new, "resolution": text(d, "resolution", required=new != "in_progress", max=500), "updated_at": now(), "handled_by": g.user["_id"]}})
    audit("ticket." + new, "ticket", tid, before={"status": t["status"]}, after={"status": new})
    return jsonify(out(db().tickets.find_one({"_id": tid})))


# ---------- system admin ----------
@bp.get("/system/admins")
@auth(**SYS)
def admins(): return jsonify({"items": [public_user(u) for u in db().users.find({"role": {"$in": list(STAFF)}})]})


@bp.post("/system/admins")
@auth(**SYS)
def create_admin():
    d = body()
    email = text(d, "email", max=120).lower()
    if not EMAIL_RE.match(email): raise ApiError(422, "validation_error", "email: enter a valid email address")
    if db().users.find_one({"email": email}): raise ApiError(409, "email_taken", "An account with this email already exists.")
    u = {"_id": uid(), "name": text(d, "name", min=2, max=80), "email": email, "phone": phone(d), "role": text(d, "role", required=False, choices=STAFF, default="admin"),
         "password_hash": hash_password(check_password(d.get("password"))), "status": "active", "language": "en", "addresses": [],
         "token_version": 0, "failed_logins": 0, "created_at": now(), "updated_at": now()}
    db().users.insert_one(u)
    audit("admin.create", "user", u["_id"], after={"role": u["role"]})
    return jsonify(public_user(u)), 201


@bp.get("/system/settings")
@auth(**SYS)
def get_settings(): return jsonify(settings())


@bp.put("/system/settings")
@auth(**SYS)
def put_settings():
    d, upd = body(), {}
    for k, v in DEFAULT_SETTINGS.items():
        if k in d:
            if isinstance(v, bool):
                if not isinstance(d[k], bool): raise ApiError(422, "validation_error", f"{k} must be true or false")
                upd[k] = d[k]
            elif k == "delivery_districts":
                raw = d[k] if isinstance(d[k], list) else str(d[k] or "").split(",")
                upd[k] = list(dict.fromkeys(x.strip()[:60] for x in raw if str(x).strip()))[:100]
            elif k == "notification_templates":
                if not isinstance(d[k], dict): raise ApiError(422, "validation_error", "notification_templates must be an object")
                bad = [t for t in d[k] if t not in DEFAULT_TEMPLATES]
                if bad: raise ApiError(422, "validation_error", "Unknown template: " + ", ".join(bad))
                upd[k] = {t: str(v_).strip()[:300] for t, v_ in d[k].items() if str(v_).strip()}  # blank means "use the standard message"
            elif k == "commission_percent":
                upd[k] = number(d, k, min=0, max=50)
            else: upd[k] = number(d, k, min=0, max=100000, integer=True)
    before = settings()
    db().settings.update_one({"_id": "platform"}, {"$set": upd}, upsert=True)
    audit("settings.update", "settings", "platform", before={k: before[k] for k in upd}, after=upd)
    return jsonify(settings())


@bp.get("/system/audit")
@auth(**SYS)
def audit_log():
    q, a = {}, request.args
    for k in ("entity", "action", "actor_id", "entity_id"):
        if a.get(k): q[k] = a[k]
    return jsonify(paged(db().audit, q, [("at", -1)], out))
