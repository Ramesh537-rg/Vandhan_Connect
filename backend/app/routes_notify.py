"""In-app notifications for every signed-in user, and a dealer's own credit account."""
from flask import Blueprint, g, jsonify
from .core import *

bp = Blueprint("notify", __name__, url_prefix="/api")


@bp.get("/notifications")
@auth()
def my_notifications():
    q = {"user_id": g.user["_id"]}
    page = paged(db().notifications, q, [("at", -1)], out)
    page["unread"] = db().notifications.count_documents({**q, "read": False})
    return jsonify(page)


@bp.post("/notifications/<nid>/read")
@auth()
def mark_read(nid):
    db().notifications.update_one({"_id": nid, "user_id": g.user["_id"]}, {"$set": {"read": True}})
    return jsonify({"ok": True})


@bp.post("/notifications/read-all")
@auth()
def mark_all_read():
    db().notifications.update_many({"user_id": g.user["_id"], "read": False}, {"$set": {"read": True}})
    return jsonify({"ok": True})


@bp.get("/dealer/credit")
@auth(roles=("dealer",), approved=True)
def dealer_credit():
    """Credit limit, what is owed, and each open credit order with its due date."""
    limit = g.user.get("credit_limit") or 0
    rows = list(db().orders.find({"buyer_id": g.user["_id"], "payment.status": {"$in": ["credit_pending", "on_credit"]},
                                  "status": {"$ne": "cancelled"}}).sort("created_at", -1))
    today = now()
    orders = [{"id": o["_id"], "order_no": o["order_no"], "total": o["total"], "payment_status": o["payment"]["status"],
               "due_date": o["payment"].get("due_date"), "credit_days": o["payment"].get("credit_days"),
               "overdue": bool(o["payment"].get("due_date") and o["payment"]["due_date"] < today)} for o in rows]
    outstanding = round(sum(r["total"] for r in rows), 2)
    return jsonify({"limit": limit, "outstanding": outstanding, "available": round(max(limit - outstanding, 0), 2), "orders": orders})
