
"""Public catalogue, seller/dealer listings, wholesale browse, cart, reviews."""
import re
from flask import Blueprint, request, g, jsonify
from pymongo import ReturnDocument
from .core import *

bp = Blueprint("catalog", __name__, url_prefix="/api")
REVIEW_FIELDS = ("name", "description", "category", "photos", "origin")


# ---------- helpers ----------
def vendor_map(ids):
    ids = list(set(ids))
    users = {u["_id"]: u for u in db().users.find({"_id": {"$in": ids}})}
    apps = {a["_id"]: a for a in db().applications.find({"_id": {"$in": ids}})}
    res = {}
    for i, u in users.items():
        prof = (apps.get(i) or {}).get("profile", {})
        addr = prof.get("address", {})
        res[i] = {
            "id": i,
            "name": prof.get("business_name") or u["name"],
            "role": u["role"],
            "district": addr.get("district"),
            "state": addr.get("state"),
            "service_area": prof.get("service_area")
        }
    return res


def public_product(p, vmap):
    v = vmap.get(p["vendor_id"], {"id": p["vendor_id"], "name": "Vendor"})
    r = {
        "id": p["_id"],
        "name": p["name"],
        "description": p.get("description"),
        "category": p["category"],
        "unit": p["unit"],
        "retail_price": p["retail_price"],
        "currency": p.get("currency", "INR"),
        "stock": p["stock"],
        "stock_level": stock_level(p["stock"]),
        "photos": p["photos"],
        "origin": p.get("origin", {}),
        "vendor": v,
        "status": p["status"],
        "rating": round(p["rating_sum"] / p["rating_count"], 2) if p.get("rating_count") else None,
        "rating_count": p.get("rating_count", 0),
        # never imply certification without recorded evidence
        "verified": p["verification"]["status"] == "verified"
    }
    if p["verification"]["status"] == "verified":
        r["verification_evidence"] = [
            {"type": e["type"], "note": e.get("note")}
            for e in p["verification"]["evidence"]
        ]
    if p.get("source"):
        sv = vmap.get(p["source"]["seller_id"])
        r["traceability"] = {
            "source_seller": sv["name"] if sv else None,
            "type": "dealer_resale"
        }
    return r


def private_product(p):
    r = out(p)
    r.pop("rating_sum", None)
    return r


def sync_stock_status(pid):
    db().products.update_one(
        {"_id": pid, "status": "active", "stock": {"$lte": 0}},
        {"$set": {"status": "out_of_stock"}}
    )
    db().products.update_one(
        {"_id": pid, "status": "out_of_stock", "stock": {"$gt": 0}},
        {"$set": {"status": "active"}}
    )


def own_product(pid):
    p = db().products.find_one({
        "_id": pid,
        "vendor_id": g.user["_id"]
    })
    if not p:
        raise ApiError(404, "not_found", "Listing not found.")
    return p


def photos_field(d):
    ph = d.get("photos", [])
    if not isinstance(ph, list) or len(ph) > 8:
        raise ApiError(
            422,
            "validation_error",
            "photos: provide up to 8 uploaded photos",
            {"photos": "invalid"}
        )
    for url in ph:
        if not owned_image(url, g.user["_id"]):
            raise ApiError(
                422,
                "validation_error",
                "photos: upload photos with the image uploader first",
                {"photos": "invalid"}
            )
    if len(set(ph)) != len(ph):
        raise ApiError(
            422,
            "validation_error",
            "photos: the same photo is listed twice",
            {"photos": "duplicate"}
        )
    return ph


def origin_field(d):
    o = d.get("origin") if isinstance(d.get("origin"), dict) else {}
    return {
        "region": text(o, "region", required=False, max=80),
        "district": text(o, "district", required=False, max=60),
        "state": text(o, "state", required=False, max=60),
        "harvest_season": text(o, "harvest_season", required=False, max=60),
        "method": text(o, "method", required=False, max=120),
        "notes": text(o, "notes", required=False, max=300)
    }


def tiers_field(raw, wp, moq):
    """Optional volume tiers: each needs a higher quantity and a lower price than the one before."""
    if not raw:
        return []
    if not isinstance(raw, list) or len(raw) > 5:
        raise ApiError(
            422,
            "validation_error",
            "price_tiers: provide up to 5 tiers",
            {"price_tiers": "invalid"}
        )
    tiers, last_q, last_p = [], moq, wp
    for t in raw:
        if not isinstance(t, dict):
            raise ApiError(
                422,
                "validation_error",
                "price_tiers: each tier needs min_qty and price",
                {"price_tiers": "invalid"}
            )
        q = number(t, "min_qty", min=1, max=1000000, integer=True)
        pr = number(t, "price", min=0.01)
        if q <= last_q or pr >= last_p:
            raise ApiError(
                422,
                "validation_error",
                "price_tiers: each tier needs a higher quantity and a lower price than the one before it",
                {"price_tiers": "order"}
            )
        tiers.append({"min_qty": q, "price": pr})
        last_q, last_p = q, pr
    return tiers


def wholesale_fields(d, retail, existing=None):
    enabled = bool(
        d.get(
            "wholesale_enabled",
            existing.get("wholesale_enabled", False) if existing else False
        )
    )
    if not enabled:
        return {
            "wholesale_enabled": False,
            "wholesale_price": None,
            "moq": None,
            "price_tiers": []
        }
    src = {**(existing or {}), **d}
    # wholesale above retail is only allowed when an admin has approved an exception for this listing
    cap = None if (existing or {}).get("wholesale_exception") else retail
    wp = number(src, "wholesale_price", min=0.01, max=cap)
    moq = number(src, "moq", min=1, max=1000000, integer=True)
    return {
        "wholesale_enabled": True,
        "wholesale_price": wp,
        "moq": moq,
        "price_tiers": tiers_field(src.get("price_tiers"), wp, moq)
    }


# ---------- public ----------
@bp.get("/categories")
def categories():
    return jsonify({"categories": CATEGORIES, "units": UNITS})


@bp.get("/products")
@auth()
def list_products():
    a = request.args
    q = (
        {"status": {"$in": ["active", "out_of_stock"]}}
        if a.get("availability") == "all"
        else {"status": "active", "stock": {"$gt": 0}}
    )

    if a.get("seller_type") in ("seller", "dealer"):
        q["vendor_role"] = a["seller_type"]
    if a.get("category"):
        q["category"] = a["category"]
    if a.get("vendor_id"):
        q["vendor_id"] = a["vendor_id"]
    if a.get("q"):
        rx = {"$regex": re.escape(a["q"][:60]), "$options": "i"}
        q["$or"] = [{"name": rx}, {"description": rx}]

    price = {}
    for k, op in (("min_price", "$gte"), ("max_price", "$lte")):
        if a.get(k):
            try:
                price[op] = float(a[k])
            except ValueError:
                raise ApiError(422, "validation_error", f"{k} must be a number")

    if price:
        q["retail_price"] = price

    sort = {
        "price_asc": [("retail_price", 1)],
        "price_desc": [("retail_price", -1)]
    }.get(a.get("sort"), [("created_at", -1)])

    res = paged(db().products, q, sort, lambda x: x)
    vm = vendor_map(
        [p["vendor_id"] for p in res["items"]]
        + [
            p["source"]["seller_id"]
            for p in res["items"]
            if p.get("source")
        ]
    )
    res["items"] = [public_product(p, vm) for p in res["items"]]
    return jsonify(res)


@bp.get("/products/<pid>")
@auth()
def get_product(pid):
    p = db().products.find_one({"_id": pid})
    u = g.user
    visible = p and (
        p["status"] in ("active", "out_of_stock")
        or (
            u and (
                u["_id"] == p["vendor_id"]
                or u["role"] in STAFF
            )
        )
    )
    if not visible:
        raise ApiError(404, "not_found", "Product not found.")

    ids = [p["vendor_id"]]
    if p.get("source"):
        ids.append(p["source"]["seller_id"])

    return jsonify(public_product(p, vendor_map(ids)))


@bp.get("/public/vendors/<vid>")
def public_vendor(vid):
    u = db().users.find_one({
        "_id": vid,
        "role": {"$in": ["seller", "dealer"]},
        "status": "active"
    })
    if not u:
        raise ApiError(404, "not_found", "Vendor not found.")

    v = vendor_map([vid])[vid]
    a = db().applications.find_one({"_id": vid})
    v["about"] = a["profile"].get("about") if a else None
    v["active_listings"] = db().products.count_documents({
        "vendor_id": vid,
        "status": "active"
    })
    return jsonify(v)


@bp.get("/products/<pid>/reviews")
def product_reviews(pid):
    def m(r):
        return {
            "id": r["_id"],
            "rating": r["rating"],
            "comment": r.get("comment"),
            "reviewer": r["reviewer"],
            "created_at": r["created_at"]
        }

    return jsonify(
        paged(
            db().reviews,
            {"product_id": pid},
            [("created_at", -1)],
            m
        )
    )


@bp.post("/products/<pid>/reviews")
@auth(roles=("customer", "dealer"))
def add_review(pid):
    d = body()
    oid = text(d, "order_id")
    o = db().orders.find_one({
        "_id": oid,
        "buyer_id": g.user["_id"],
        "status": "delivered",
        "type": "retail"
    })

    if not o or not any(i["product_id"] == pid for i in o["items"]):
        raise ApiError(
            403,
            "not_eligible",
            "You can review a product only after it has been delivered to you."
        )

    if db().reviews.find_one({"order_id": oid, "product_id": pid}):
        raise ApiError(
            409,
            "duplicate",
            "You already reviewed this product for this order."
        )

    rating = number(d, "rating", min=1, max=5, integer=True)
    db().reviews.insert_one({
        "_id": uid(),
        "product_id": pid,
        "order_id": oid,
        "user_id": g.user["_id"],
        "rating": rating,
        "comment": text(d, "comment", required=False, max=500),
        "reviewer": g.user["name"].split()[0],
        "created_at": now()
    })
    db().products.update_one(
        {"_id": pid},
        {"$inc": {"rating_sum": rating, "rating_count": 1}}
    )
    return jsonify({"ok": True}), 201


# ---------- wholesale browse (approved dealers only) ----------
@bp.get("/wholesale/products")
@auth(roles=("dealer",), approved=True)
def wholesale_products():
    q = {
        "status": "active",
        "wholesale_enabled": True,
        "vendor_role": "seller",
        "$or": [
            {"unit": unit, "stock": {"$gte": minimum}}
            for unit, minimum in WHOLESALE_MIN_STOCK_BY_UNIT.items()
        ]
    }

    if request.args.get("category"):
        q["category"] = request.args["category"]
    if request.args.get("q"):
        q["name"] = {
            "$regex": re.escape(request.args["q"][:60]),
            "$options": "i"
        }

    q["$expr"] = {"$gte": ["$stock", "$moq"]}
    res = paged(db().products, q, [("created_at", -1)])
    vm = vendor_map([p["vendor_id"] for p in res["items"]])
    res["items"] = [
        {
            **public_product(p, vm),
            "wholesale_price": p["wholesale_price"],
            "moq": p["moq"],
            "price_tiers": p.get("price_tiers") or []
        }
        for p in res["items"]
    ]
    return jsonify(res)


# ---------- vendor listings (seller + dealer) ----------
VENDOR = dict(roles=("seller", "dealer"), approved=True)


@bp.get("/vendor/products")
@auth(**VENDOR)
def my_products():
    q = {"vendor_id": g.user["_id"]}
    if request.args.get("status"):
        q["status"] = request.args["status"]

    res = paged(
        db().products,
        q,
        [("created_at", -1)],
        private_product
    )
    res["low_stock_threshold"] = settings()["low_stock_threshold"]
    return jsonify(res)


@bp.get("/vendor/products/<pid>")
@auth(**VENDOR)
def my_product(pid):
    return jsonify(private_product(own_product(pid)))


@bp.post("/vendor/products")
@auth(**VENDOR)
def create_product():
    d, u = body(), g.user
    base = {
        "_id": uid(),
        "vendor_id": u["_id"],
        "vendor_role": u["role"],
        "status": "active",
        "rejection_reason": None,
        "verification": {"status": "unverified", "evidence": []},
        "rating_sum": 0,
        "rating_count": 0,
        "source": None,
        "currency": "INR",
        "created_at": now(),
        "updated_at": now()
    }

    retail = number(d, "retail_price", min=0.01, max=1000000)

    if u["role"] == "seller":
        p = {
            **base,
            "name": text(d, "name", min=3, max=120),
            "description": text(d, "description", required=False, max=1500),
            "category": text(d, "category", choices=CATEGORIES),
            "unit": text(d, "unit", choices=UNITS),
            "retail_price": retail,
            "stock": number(d, "stock", min=0, max=1000000, integer=True),
            "photos": photos_field(d),
            "origin": origin_field(d),
            **wholesale_fields(d, retail)
        }
        db().products.insert_one(p)

    else:
        # dealer resale listing, linked to received inventory for traceability
        if "photos" in d:
            raise ApiError(403, "seller_only", "Only seller accounts can upload product photos.")
        inv_id = text(d, "inventory_id")
        qty = number(d, "quantity", min=1, max=1000000, integer=True)

        inv = db().inventory.find_one({
            "_id": inv_id,
            "dealer_id": u["_id"]
        })
        if not inv:
            raise ApiError(404, "not_found", "Inventory item not found.")

        r = db().inventory.update_one(
            {
                "_id": inv_id,
                "dealer_id": u["_id"],
                "available": {"$gte": qty}
            },
            {"$inc": {"available": -qty, "listed": qty}}
        )
        if not r.modified_count:
            raise ApiError(
                422,
                "exceeds_inventory",
                f"You can list at most {inv['available']} {inv['unit']} of this item."
            )

        source_product = db().products.find_one({"_id": inv["source_product_id"]})
        p = {
            **base,
            "name": text(d, "name", required=False, max=120, default=inv["name"]),
            "description": text(d, "description", required=False, max=1500),
            "category": inv["category"],
            "unit": inv["unit"],
            "retail_price": retail,
            "stock": qty,
            "photos": (source_product or {}).get("photos", []),
            "origin": inv["origin"],
            "wholesale_enabled": False,
            "wholesale_price": None,
            "moq": None,
            "price_tiers": [],
            "source": {
                "inventory_id": inv_id,
                "order_id": inv["order_id"],
                "product_id": inv["source_product_id"],
                "seller_id": inv["seller_id"]
            }
        }

        try:
            db().products.insert_one(p)
        except Exception:
            db().inventory.update_one(
                {"_id": inv_id},
                {"$inc": {"available": qty, "listed": -qty}}
            )
            raise

    if u["role"] == "seller":
        if p["stock"] > 0:
            log_move(
                u["_id"],
                "opening",
                p["stock"],
                product_id=p["_id"],
                reason="Opening stock"
            )
    else:
        log_move(
            u["_id"],
            "listed",
            -qty,
            inventory_id=inv_id,
            reason="Listed as resale"
        )
        log_move(
            u["_id"],
            "opening",
            qty,
            product_id=p["_id"],
            reason="Resale listing created"
        )

    sync_stock_status(p["_id"])
    created = db().products.find_one({"_id": p["_id"]})
    audit(
        "product.create",
        "product",
        p["_id"],
        after={"status": created["status"]}
    )
    return jsonify(private_product(created)), 201


@bp.put("/vendor/products/<pid>")
@auth(**VENDOR)
def edit_product(pid):
    p, d = own_product(pid), body()

    if p["status"] == "archived":
        raise ApiError(409, "archived", "Archived listings cannot be edited.")

    upd = {}

    if "name" in d:
        upd["name"] = text(d, "name", min=3, max=120)
    if "description" in d:
        upd["description"] = text(d, "description", required=False, max=1500)
    if "photos" in d and g.user["role"] != "seller":
        raise ApiError(403, "seller_only", "Only seller accounts can upload product photos.")
    if "photos" in d:
        upd["photos"] = photos_field(d)
    if "retail_price" in d:
        upd["retail_price"] = number(d, "retail_price", min=0.01, max=1000000)
    if "origin" in d and p["vendor_role"] == "seller":
        upd["origin"] = origin_field(d)

    if p["vendor_role"] == "seller":
        if "category" in d:
            upd["category"] = text(d, "category", choices=CATEGORIES)
        if "unit" in d:
            upd["unit"] = text(d, "unit", choices=UNITS)
        if "stock" in d and p["status"] == "draft":
            upd["stock"] = number(d, "stock", min=0, max=1000000, integer=True)

        if any(
            k in d
            for k in (
                "wholesale_enabled",
                "wholesale_price",
                "moq",
                "retail_price",
                "price_tiers"
            )
        ):
            upd.update(
                wholesale_fields(
                    d,
                    upd.get("retail_price", p["retail_price"]),
                    p
                )
            )

    upd["updated_at"] = now()

    db().products.update_one(
        {"_id": pid},
        {"$set": upd}
    )

    if "stock" in upd and upd["stock"] != p["stock"]:
        log_move(
            g.user["_id"],
            "adjustment",
            upd["stock"] - p["stock"],
            product_id=pid,
            reason="Draft stock edited"
        )

    audit(
        "product.edit",
        "product",
        pid,
        before={"status": p["status"]},
        after={"status": upd.get("status", p["status"])}
    )

    return jsonify(
        private_product(db().products.find_one({"_id": pid}))
    )


@bp.post("/vendor/products/<pid>/submit")
@auth(**VENDOR)
def submit_product(pid):
    p = own_product(pid)

    if p["status"] not in ("draft", "rejected", "pending_review"):
        raise ApiError(
            409,
            "bad_state",
            "Only draft, rejected or legacy pending listings can be published."
        )

    if not p["photos"] or not p["origin"].get("region"):
        raise ApiError(
            422,
            "incomplete_listing",
            "Add at least one photo and the origin region before submitting."
        )

    # Seller/dealer listings become active without admin product approval.
    new = "active"

    db().products.update_one(
        {"_id": pid},
        {
            "$set": {
                "status": new,
                "rejection_reason": None,
                "updated_at": now()
            }
        }
    )

    sync_stock_status(pid)

    audit(
        "product.submit",
        "product",
        pid,
        before={"status": p["status"]},
        after={"status": new}
    )

    return jsonify(
        private_product(db().products.find_one({"_id": pid}))
    )


def _transition(pid, allowed, new, action):
    p = own_product(pid)

    if p["status"] not in allowed:
        raise ApiError(
            409,
            "bad_state",
            f"Cannot {action} a listing that is {p['status']}."
        )

    if p.get("paused_by_admin") and action == "resume":
        raise ApiError(
            403,
            "paused_by_admin",
            "An admin paused this listing. Contact support."
        )

    db().products.update_one(
        {"_id": pid},
        {"$set": {"status": new, "updated_at": now()}}
    )

    sync_stock_status(pid)

    audit(
        f"product.{action}",
        "product",
        pid,
        before={"status": p["status"]},
        after={"status": new}
    )

    return jsonify(
        private_product(db().products.find_one({"_id": pid}))
    )


@bp.post("/vendor/products/<pid>/pause")
@auth(**VENDOR)
def pause(pid):
    return _transition(
        pid,
        ("active", "out_of_stock"),
        "paused",
        "pause"
    )


@bp.post("/vendor/products/<pid>/resume")
@auth(**VENDOR)
def resume(pid):
    return _transition(
        pid,
        ("paused",),
        "active",
        "resume"
    )


@bp.post("/vendor/products/<pid>/archive")
@auth(**VENDOR)
def archive(pid):
    p = own_product(pid)

    if p["status"] == "archived":
        raise ApiError(409, "bad_state", "Listing is already archived.")

    prev = db().products.find_one_and_update(
        {"_id": pid},
        {
            "$set": {
                "status": "archived",
                "stock": 0,
                "updated_at": now()
            }
        },
        return_document=ReturnDocument.BEFORE
    )

    if p.get("source") and prev["stock"] > 0:
        db().inventory.update_one(
            {"_id": p["source"]["inventory_id"]},
            {
                "$inc": {
                    "available": prev["stock"],
                    "listed": -prev["stock"]
                }
            }
        )
        log_move(
            g.user["_id"],
            "unlisted",
            prev["stock"],
            inventory_id=p["source"]["inventory_id"],
            reason="Listing archived"
        )

    if prev["stock"] > 0:
        log_move(
            g.user["_id"],
            "adjustment",
            -prev["stock"],
            product_id=pid,
            reason="Listing archived"
        )

    audit(
        "product.archive",
        "product",
        pid,
        before={"status": p["status"]},
        after={"status": "archived"}
    )

    return jsonify(
        private_product(db().products.find_one({"_id": pid}))
    )


@bp.post("/vendor/products/<pid>/adjust-stock")
@auth(**VENDOR)
def adjust_stock(pid):
    """delta>0 adds stock (dealers draw it from inventory); delta<0 removes it.
    kind=damaged writes removed units off (dealers must give a reason and a photo as evidence)."""
    p, d = own_product(pid), body()

    delta = number(
        d,
        "delta",
        integer=True,
        min=-1000000,
        max=1000000
    )
    kind = text(
        d,
        "kind",
        required=False,
        choices=("adjustment", "damaged"),
        default="adjustment"
    )
    reason = text(d, "reason", required=False, max=200)

    if p["status"] == "archived" or delta == 0:
        raise ApiError(409, "bad_state", "Nothing to adjust.")

    ev = d.get("evidence_url")
    if ev is not None and not owned_image(ev, g.user["_id"]):
        raise ApiError(
            422,
            "validation_error",
            "evidence_url: upload the photo first",
            {"evidence_url": "invalid"}
        )

    if kind == "damaged":
        if delta > 0 or not reason:
            raise ApiError(
                422,
                "validation_error",
                "reason: damaged stock needs a negative quantity and a reason",
                {"reason": "required"}
            )
        if g.user["role"] == "dealer" and not ev:
            raise ApiError(
                422,
                "validation_error",
                "evidence_url: dealers must attach a photo of damaged goods",
                {"evidence_url": "required"}
            )

    src = p.get("source")

    if src and delta > 0:
        r = db().inventory.update_one(
            {
                "_id": src["inventory_id"],
                "available": {"$gte": delta}
            },
            {
                "$inc": {
                    "available": -delta,
                    "listed": delta
                }
            }
        )
        if not r.modified_count:
            raise ApiError(
                422,
                "exceeds_inventory",
                "Not enough unlisted dealer inventory."
            )

    r = db().products.update_one(
        {"_id": pid, "stock": {"$gte": -delta}},
        {"$inc": {"stock": delta}}
    )

    if not r.modified_count:
        if src and delta > 0:
            db().inventory.update_one(
                {"_id": src["inventory_id"]},
                {
                    "$inc": {
                        "available": delta,
                        "listed": -delta
                    }
                }
            )
        raise ApiError(
            422,
            "negative_stock",
            "Stock cannot go below zero."
        )

    if src and delta < 0:
        inc = (
            {"listed": delta, "damaged": -delta}
            if kind == "damaged"
            else {"available": -delta, "listed": delta}
        )
        db().inventory.update_one(
            {"_id": src["inventory_id"]},
            {"$inc": inc}
        )

    sync_stock_status(pid)

    log_move(
        g.user["_id"],
        kind,
        delta,
        product_id=pid,
        reason=reason,
        evidence_url=ev
    )

    if src and kind == "adjustment":
        log_move(
            g.user["_id"],
            "listed" if delta > 0 else "unlisted",
            -delta,
            inventory_id=src["inventory_id"],
            reason=reason
        )

    audit(
        "product.stock",
        "product",
        pid,
        after={"delta": delta, "kind": kind},
        note=reason
    )

    return jsonify(
        private_product(db().products.find_one({"_id": pid}))
    )


# ---------- dealer inventory + stock ledger ----------
def inventory_view(i):
    """Inventory lot plus figures derived from retail orders on its resale listings (so they cannot drift)."""
    r = out(i)

    pids = [
        x["_id"]
        for x in db().products.find(
            {"source.inventory_id": i["_id"]},
            {"_id": 1}
        )
    ]

    reserved = sold = delivered = 0

    if pids:
        for o in db().orders.find({
            "type": "retail",
            "status": {"$ne": "cancelled"},
            "items.product_id": {"$in": pids}
        }):
            n = sum(
                it["quantity"]
                for it in o["items"]
                if it["product_id"] in pids
            )
            if o["status"] == "pending_payment":
                reserved += n
            else:
                sold += n
                if o["status"] == "delivered":
                    delivered += n

    ret = i.get("returned", 0)
    r.update(
        reserved=reserved,
        sold=max(sold - ret, 0),
        returned=ret,
        damaged=i.get("damaged", 0),
        written_off=i.get("written_off", 0),
        returnable=max(delivered - ret, 0)
    )
    return r


@bp.get("/dealer/inventory")
@auth(roles=("dealer",), approved=True)
def inventory():
    return jsonify(
        paged(
            db().inventory,
            {"dealer_id": g.user["_id"]},
            [("created_at", -1)],
            inventory_view
        )
    )


@bp.post("/dealer/inventory/<iid>/adjust")
@auth(roles=("dealer",), approved=True)
def inventory_adjust(iid):
    """Damaged goods, customer returns and write-offs, each with a reason (and photo evidence for damage/returns)."""
    d = body()

    inv = db().inventory.find_one({
        "_id": iid,
        "dealer_id": g.user["_id"]
    })
    if not inv:
        raise ApiError(404, "not_found", "Inventory item not found.")

    kind = text(d, "kind", choices=("damaged", "return", "adjustment"))
    qty = number(d, "quantity", min=1, max=1000000, integer=True)
    reason = text(d, "reason", min=5, max=200)
    ev = d.get("evidence_url")

    if (
        (kind in ("damaged", "return") and not ev)
        or (ev is not None and not owned_image(ev, g.user["_id"]))
    ):
        raise ApiError(
            422,
            "validation_error",
            "evidence_url: upload a photo as evidence",
            {"evidence_url": "required"}
        )

    guard = {"_id": iid, "dealer_id": g.user["_id"]}

    if kind == "return":
        if qty > inventory_view(inv)["returnable"]:
            raise ApiError(
                422,
                "exceeds_sold",
                "You can only return units from delivered customer orders."
            )
        upd, signed = {"$inc": {"available": qty, "returned": qty}}, qty

    else:
        # stock leaves the unlisted pool; "adjustment" is a write-down only
        guard["available"] = {"$gte": qty}
        upd = {
            "$inc": {
                "available": -qty,
                "damaged" if kind == "damaged" else "written_off": qty
            }
        }
        signed = -qty

    if not db().inventory.update_one(guard, upd).modified_count:
        raise ApiError(
            422,
            "exceeds_inventory",
            f"Only {inv['available']} {inv['unit']} are unlisted and available."
        )

    log_move(
        g.user["_id"],
        kind,
        signed,
        inventory_id=iid,
        reason=reason,
        evidence_url=ev
    )

    audit(
        "inventory." + kind,
        "inventory",
        iid,
        after={"quantity": qty},
        note=reason
    )

    return jsonify(
        inventory_view(db().inventory.find_one({"_id": iid}))
    )


@bp.get("/vendor/stock-movements")
@auth(**VENDOR)
def stock_movements():
    q = {"owner_id": g.user["_id"]}

    for k in ("product_id", "inventory_id", "type"):
        if request.args.get(k):
            q[k] = request.args[k]

    names = {}

    def row(m):
        key, coll = (
            (m["product_id"], db().products)
            if m.get("product_id")
            else (m.get("inventory_id"), db().inventory)
        )

        if key not in names:
            x = coll.find_one({"_id": key}, {"name": 1})
            names[key] = x["name"] if x else None

        return {
            **out(m),
            "name": names[key],
            "scope": "listing" if m.get("product_id") else "stock lot"
        }

    return jsonify(
        paged(
            db().stock_movements,
            q,
            [("at", -1)],
            row
        )
    )


# ---------- cart (customers) ----------
def cart_view(uid_):
    cart = db().carts.find_one({"_id": uid_}) or {"items": []}

    prods = {
        p["_id"]: p
        for p in db().products.find({
            "_id": {
                "$in": [i["product_id"] for i in cart["items"]]
            }
        })
    }

    vm = vendor_map([p["vendor_id"] for p in prods.values()])
    items, total = [], 0

    for i in cart["items"]:
        p = prods.get(i["product_id"])
        issue = None

        if not p or p["status"] != "active":
            issue = "unavailable"
        elif i["quantity"] > p["stock"]:
            issue = f"only {p['stock']} available"

        line = round(p["retail_price"] * i["quantity"], 2) if p else 0

        if not issue:
            total += line

        items.append({
            "product_id": i["product_id"],
            "quantity": i["quantity"],
            "issue": issue,
            "line_total": line,
            "product": public_product(p, vm) if p else None
        })

    return {
        "items": items,
        "total": round(total, 2)
    }


@bp.get("/cart")
@auth(roles=("customer",))
def get_cart():
    return jsonify(cart_view(g.user["_id"]))


@bp.put("/cart/items")
@auth(roles=("customer",))
def set_cart_item():
    d = body()

    pid = text(d, "product_id")
    qty = number(d, "quantity", min=0, max=100000, integer=True)

    p = db().products.find_one({
        "_id": pid,
        "status": "active"
    })

    if qty > 0:
        if not p:
            raise ApiError(404, "not_found", "Product is not available.")
        if qty > p["stock"]:
            raise ApiError(
                422,
                "exceeds_stock",
                f"Only {p['stock']} {p['unit']} available."
            )

    cart = db().carts.find_one(
        {"_id": g.user["_id"]}
    ) or {
        "_id": g.user["_id"],
        "items": []
    }

    items = [
        i for i in cart["items"]
        if i["product_id"] != pid
    ]

    if qty > 0:
        items.append({
            "product_id": pid,
            "quantity": qty
        })

    db().carts.replace_one(
        {"_id": g.user["_id"]},
        {
            "_id": g.user["_id"],
            "items": items
        },
        upsert=True
    )

    return jsonify(cart_view(g.user["_id"]))


@bp.delete("/cart")
@auth(roles=("customer",))
def clear_cart():
    db().carts.delete_one({"_id": g.user["_id"]})
    return jsonify({
        "items": [],
        "total": 0
    })
