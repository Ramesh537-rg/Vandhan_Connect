"""Shared helpers: errors, validation, auth/RBAC, audit log, pagination, settings."""
import re, uuid, time, threading, math
from datetime import datetime, timezone, timedelta
from functools import wraps

import bcrypt, jwt
from flask import current_app, request, g
from werkzeug.security import check_password_hash

LANGUAGES = ("en", "te", "hi")
ROLES = ("customer", "seller", "dealer", "delivery_partner", "admin", "system_admin")
SELF_REGISTER = ("customer", "seller", "dealer", "delivery_partner")
STAFF = ("admin", "system_admin")
INACTIVE = ("suspended", "closed", "rejected")
UNITS = ("kg", "g", "litre", "ml", "piece", "pack", "bundle", "dozen")
WHOLESALE_MIN_STOCK = 50
WHOLESALE_MIN_STOCK_BY_UNIT = {
    "kg": WHOLESALE_MIN_STOCK,
    "litre": WHOLESALE_MIN_STOCK,
    "g": WHOLESALE_MIN_STOCK * 1000,
    "ml": WHOLESALE_MIN_STOCK * 1000,
    "piece": WHOLESALE_MIN_STOCK,
    "pack": WHOLESALE_MIN_STOCK,
    "bundle": WHOLESALE_MIN_STOCK,
    "dozen": WHOLESALE_MIN_STOCK
}
CATEGORIES = ["honey", "tamarind", "mahua", "gum_karaya", "medicinal_herbs", "soapnut", "shikakai",
              "tendu_leaves", "bamboo_products", "broom_grass", "nuts_seeds", "spices", "other"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[6-9]\d{9}$")


def normalize_phone(v):
    """Accepts 10 digits, +91, 91 or a leading 0 (spaces and dashes are ignored) and returns the 10-digit number, or None."""
    digits = re.sub(r"[\s-]", "", str(v or ""))
    if digits.startswith("+91"): digits = digits[3:]
    elif digits.startswith("91") and len(digits) == 12: digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11: digits = digits[1:]
    return digits if PHONE_RE.match(digits) else None
DEFAULT_SETTINGS = {
    "unpaid_expiry_minutes": 30, "credit_expiry_hours": 48,
    "low_stock_threshold": 5, "retail_delivery_fee": 40, "max_failed_logins": 5, "lockout_minutes": 15,
    "wholesale_tax_percent": 0, "wholesale_shipping_fee": 0, "image_retention_days": 30,
    "commission_percent": 0, "delivery_districts": [], "notification_templates": {},
}
# Notification text per language. English uses DEFAULT_TEMPLATES (and any admin override).
NOTIFY_TEXT = {
    "te": {
        "order_status": "ఆర్డర్ {order_no} ఇప్పుడు {status} స్థితిలో ఉంది.",
        "payment_confirmed": "ఆర్డర్ {order_no} కోసం చెల్లింపు అందింది.",
        "application_decision": "మీ {role} దరఖాస్తు {decision} అయింది.",
        "delivery_assigned": "ఆర్డర్ {order_no} డెలివరీ కోసం మీకు అందించబడింది. కేటాయించడానికి అంగీకరించండి.",
        "delivery_update": "ఆర్డర్ {order_no}: డెలివరీ {status}.",
        "order_message": "{sender} ఆర్డర్ {order_no} గురించి మీకు సందేశం పంపారు.",
        "return_update": "ఆర్డర్ {order_no} రిటర్న్ అభ్యర్థన {status}.",
        "bulk_order": "కొత్త బల్క్ ఆర్డర్ {order_no}: {product} {qty} {unit}.",
        "stock_received": "బల్క్ ఆర్డర్ {order_no}: డీలర్ {qty} {unit} అందినట్లు నిర్ధారించారు.",
        "credit_decision": "ఆర్డర్ {order_no} కోసం క్రెడిట్ నిబంధనలు {decision}.",
        "credit_paid": "ఆర్డర్ {order_no} కోసం చెల్లింపు అందినట్లు నమోదైంది.",
        "refund_processed": "ఆర్డర్ {order_no} కోసం ₹{amount} రీఫండ్ చెల్లింపు సంస్థ ద్వారా ప్రాసెస్ అయింది.",
    },
    "hi": {
        "order_status": "ऑर्डर {order_no} अब {status} है।",
        "payment_confirmed": "ऑर्डर {order_no} का भुगतान मिल गया है।",
        "application_decision": "आपका {role} आवेदन {decision} हुआ है।",
        "delivery_assigned": "ऑर्डर {order_no} डिलीवरी के लिए आपको दिया गया है। इसे लेने के लिए स्वीकार करें।",
        "delivery_update": "ऑर्डर {order_no}: डिलीवरी {status} है।",
        "order_message": "{sender} ने ऑर्डर {order_no} के बारे में संदेश भेजा।",
        "return_update": "ऑर्डर {order_no} का रिटर्न अनुरोध {status} है।",
        "bulk_order": "नया बल्क ऑर्डर {order_no}: {product} {qty} {unit}।",
        "stock_received": "बल्क ऑर्डर {order_no}: डीलर ने {qty} {unit} प्राप्ति की पुष्टि की।",
        "credit_decision": "ऑर्डर {order_no} के लिए क्रेडिट शर्तें {decision} हुईं।",
        "credit_paid": "ऑर्डर {order_no} का भुगतान प्राप्त दर्ज किया गया।",
        "refund_processed": "ऑर्डर {order_no} के लिए ₹{amount} का रिफंड भुगतान प्रदाता ने संसाधित किया।",
    },
}
# Translated status, decision and role words used inside those messages.
NOTIFY_WORDS = {
    "te": {"confirmed": "నిర్ధారించబడింది", "preparing": "సిద్ధం చేస్తున్నారు", "ready for pickup": "పికప్‌కు సిద్ధం",
           "in transit": "రవాణాలో ఉంది", "delivered": "డెలివరీ అయింది", "delivery failed": "డెలివరీ విఫలం",
           "cancelled": "రద్దు చేయబడింది", "returned": "తిరిగి పంపబడింది", "attempted": "ప్రయత్నించారు", "accepted": "అంగీకరించారు",
           "picked up": "తీసుకున్నారు", "approved": "ఆమోదించబడింది", "rejected": "తిరస్కరించబడింది", "under review": "సమీక్షలో ఉంది",
           "suspended": "నిలిపివేయబడింది", "seller": "విక్రేత", "dealer": "డీలర్", "accepted credit": "అంగీకరించారు",
           "on credit": "క్రెడిట్‌లో", "paid": "చెల్లించబడింది", "pending payment": "చెల్లింపు పెండింగ్"},
    "hi": {"confirmed": "पुष्टि हुआ", "preparing": "तैयार हो रहा है", "ready for pickup": "पिकअप के लिए तैयार",
           "in transit": "रास्ते में", "delivered": "पहुँचा दिया", "delivery failed": "डिलीवरी असफल",
           "cancelled": "रद्द", "returned": "लौटाया गया", "attempted": "प्रयास किया", "accepted": "स्वीकार",
           "picked up": "उठाया गया", "approved": "स्वीकृत", "rejected": "अस्वीकृत", "under review": "समीक्षा में",
           "suspended": "निलंबित", "seller": "विक्रेता", "dealer": "डीलर", "accepted credit": "स्वीकार",
           "on credit": "उधार पर", "paid": "भुगतान हुआ", "pending payment": "भुगतान बाकी"},
}
# Message text for in-app notifications and queued emails. Admins can override any key in platform settings.
DEFAULT_TEMPLATES = {
    "order_status": "Order {order_no} is now {status}.",
    "payment_confirmed": "We received payment for order {order_no}.",
    "application_decision": "Your {role} application was {decision}.",
    "delivery_assigned": "Order {order_no} is offered to you. Accept it to claim the delivery.",
    "delivery_update": "Order {order_no}: delivery is {status}.",
    "order_message": "{sender} sent you a message about order {order_no}.",
    "return_update": "The return request for order {order_no} is {status}.",
    "bulk_order": "New bulk order {order_no}: {qty} {unit} of {product}.",
    "stock_received": "Bulk order {order_no}: the dealer confirmed {qty} {unit} received.",
    "credit_decision": "Credit terms for order {order_no} were {decision}.",
    "credit_paid": "Payment for order {order_no} was recorded as received.",
    "refund_processed": "Refund of ₹{amount} for order {order_no} was processed by the payment provider.",
}
PHOTO_RE = re.compile(r"^/api/uploads/([0-9a-f]{32})\.(jpg|png|webp)$")
MOVE_TYPES = ("opening", "sale", "dealer_bulk_sale", "return", "adjustment", "damaged", "received", "listed", "unlisted")


class ApiError(Exception):
    def __init__(self, status, code, message, details=None):
        self.status, self.code, self.message, self.details = status, code, message, details


def db():
    return current_app.extensions["db"]


def uid():
    return uuid.uuid4().hex


_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"


def now():
    return datetime.now(timezone.utc).strftime(_FMT)


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).strftime(_FMT)


def settings():
    doc = db().settings.find_one({"_id": "platform"}) or {}
    return {**DEFAULT_SETTINGS, **{k: v for k, v in doc.items() if k in DEFAULT_SETTINGS}}


def later(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime(_FMT)


class _Safe(dict):
    def __missing__(self, key): return "{" + key + "}"


def notify(user_id, kind, **fields):
    """In-app notification for one user, in that user's language, plus a queued email when the user has an address.
    Sending email needs a mail provider; until one is configured the outbox keeps the messages.
    Admin message overrides apply to English only; Telugu and Hindi use the built-in wording."""
    u = db().users.find_one({"_id": user_id}, {"email": 1, "language": 1}) or {}
    lang = u.get("language") if u.get("language") in ("te", "hi") else "en"
    tpl = NOTIFY_TEXT[lang] if lang != "en" else {**DEFAULT_TEMPLATES, **(settings().get("notification_templates") or {})}
    words = NOTIFY_WORDS.get(lang, {})
    values = {k: (words.get(v, v) if k in ("status", "decision", "role") and isinstance(v, str) else v)
              for k, v in fields.items() if k != "order_id"}
    body_text = tpl.get(kind, DEFAULT_TEMPLATES.get(kind, kind)).format_map(_Safe(values))
    order_id = fields.get("order_id")
    db().notifications.insert_one({"_id": uid(), "user_id": user_id, "kind": kind, "body": body_text, "order_id": order_id,
                                   "read": False, "at": now()})
    if u.get("email"):
        db().outbox.insert_one({"_id": uid(), "channel": "email", "to": u["email"], "body": body_text, "status": "queued", "at": now()})


def check_zone(district):
    """If the admin has listed delivery districts, orders outside them are refused."""
    zones = [z.lower() for z in settings().get("delivery_districts") or []]
    if zones and (district or "").strip().lower() not in zones:
        raise ApiError(422, "outside_zone", f"We do not deliver to {district} yet.")


# ---------- validation ----------
def body():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    return d


def _bad(k, msg):
    raise ApiError(422, "validation_error", f"{k}: {msg}", {k: msg})


def text(d, k, required=True, min=1, max=200, choices=None, default=None):
    v = d.get(k)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required and default is None:
            _bad(k, "is required")
        return default
    if not isinstance(v, str):
        _bad(k, "must be text")
    v = v.strip()
    if len(v) < min or len(v) > max:
        _bad(k, f"must be {min}-{max} characters")
    if choices is not None and v not in choices:
        _bad(k, "must be one of " + ", ".join(choices))
    return v


def number(d, k, required=True, min=None, max=None, integer=False, default=None):
    v = d.get(k)
    if v is None or v == "":
        if required and default is None:
            _bad(k, "is required")
        return default
    if isinstance(v, bool):
        _bad(k, "must be a number")
    try:
        if integer:
            if isinstance(v, float) and not v.is_integer():
                raise ValueError
            n = int(v)
        else:
            n = round(float(v), 2)
    except (ValueError, TypeError):
        _bad(k, "must be a " + ("whole number" if integer else "number"))
    if min is not None and n < min:
        _bad(k, f"must be at least {min}")
    if max is not None and n > max:
        _bad(k, f"must be at most {max}")
    return n


def coordinate(d, k, low, high, required=True):
    value = d.get(k)
    if value is None or value == "":
        if required:
            _bad(k, "is required")
        return None
    if isinstance(value, bool):
        _bad(k, "must be a valid coordinate")
    try:
        value = float(value)
    except (TypeError, ValueError):
        _bad(k, "must be a valid coordinate")
    if not math.isfinite(value) or not low <= value <= high:
        _bad(k, "coordinate is out of range")
    return round(value, 6)


def phone(d, k="phone", required=True):
    v = text(d, k, required=required, max=15)
    if v and not PHONE_RE.match(v):
        _bad(k, "must be a valid 10-digit mobile number")
    return v


def pincode(d, k="pincode"):
    v = text(d, k, max=6, min=6)
    if not v.isdigit():
        _bad(k, "must be 6 digits")
    return v


# ---------- serialisation / pagination ----------
def out(doc, drop=()):
    if doc is None:
        return None
    r = {("id" if k == "_id" else k): v for k, v in doc.items() if k not in drop}
    return r


def paged(coll, query, sort, mapper=lambda x: x):
    try:
        page = max(int(request.args.get("page", 1)), 1)
        per = min(max(int(request.args.get("per_page", 20)), 1), 50)
    except ValueError:
        raise ApiError(422, "validation_error", "page and per_page must be numbers")
    total = coll.count_documents(query)
    rows = coll.find(query).sort(sort).skip((page - 1) * per).limit(per)
    return {"items": [mapper(x) for x in rows], "page": page, "per_page": per,
            "total": total, "pages": (total + per - 1) // per}


# ---------- auth ----------
def make_token(user):
    exp = datetime.now(timezone.utc) + timedelta(hours=12)
    return jwt.encode({"sub": user["_id"], "role": user["role"], "ver": user.get("token_version", 0), "exp": exp},
                      current_app.config["SECRET_KEY"], algorithm="HS256")


def hash_password(pw):
    """bcrypt, per the architecture plan. Passwords are capped at 72 bytes by bcrypt itself."""
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(12)).decode()


def verify_password(stored, pw):
    """bcrypt hashes, plus the older werkzeug hashes from before the switch (re-hashed on the next login)."""
    if stored.startswith("$2"):
        return bcrypt.checkpw(pw.encode(), stored.encode())
    return check_password_hash(stored, pw)


def is_approved(user):
    """Restricted capabilities need an active account and (for sellers/dealers) an approved application."""
    if user["status"] != "active":
        return False
    if user["role"] in ("seller", "dealer"):
        a = db().applications.find_one({"_id": user["_id"]})
        return bool(a and a["status"] == "approved")
    return True


def auth(roles=None, approved=False, optional=False):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            g.user = None
            h = request.headers.get("Authorization", "")
            user = None
            if h.startswith("Bearer "):
                try:
                    p = jwt.decode(h[7:], current_app.config["SECRET_KEY"], algorithms=["HS256"])
                    user = db().users.find_one({"_id": p["sub"]})
                    if user and user["status"] not in INACTIVE and p.get("ver", 0) != user.get("token_version", 0):
                        user = None
                except jwt.PyJWTError:
                    user = None
            if user is None:
                if optional:
                    return fn(*a, **kw)
                raise ApiError(401, "unauthenticated", "Please log in to continue.")
            if user["status"] in INACTIVE:
                if optional:
                    return fn(*a, **kw)
                raise ApiError(403, "account_inactive", f"This account is {user['status']}.")
            g.user = user
            if roles and user["role"] not in roles:
                raise ApiError(403, "forbidden", "Your role cannot perform this action.")
            if approved and not is_approved(user):
                raise ApiError(403, "not_approved", "Your account must be approved before using this feature.")
            return fn(*a, **kw)
        return wrapper
    return deco


# ---------- rate limiting (in-process; use a shared store such as Redis when running several workers) ----------
_rl_lock = threading.Lock()
_rl_hits = {}


def rate_limit(name, limit, window=60):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if current_app.config.get("RATE_LIMITS_ENABLED", True):
                key, t = (name, request.remote_addr), time.monotonic()
                with _rl_lock:
                    hits = [h for h in _rl_hits.get(key, []) if t - h < window]
                    if len(hits) >= limit:
                        raise ApiError(429, "rate_limited", "Too many attempts. Please wait a minute and try again.")
                    hits.append(t)
                    _rl_hits[key] = hits
            return fn(*a, **kw)
        return wrapper
    return deco


# ---------- audit ----------
def audit(action, entity, entity_id, before=None, after=None, note=None, actor=None):
    a = actor or getattr(g, "user", None)
    db().audit.insert_one({
        "_id": uid(), "at": now(), "actor_id": a["_id"] if a else None, "actor_role": a["role"] if a else "system",
        "action": action, "entity": entity, "entity_id": entity_id, "before": before, "after": after, "note": note,
        "request_id": getattr(g, "request_id", None)})


# ---------- tickets ----------
def create_ticket(user, type_, subject, message, order_id=None, product_id=None, auto=False):
    t = {"_id": uid(), "type": type_, "subject": subject, "message": message, "order_id": order_id,
         "product_id": product_id, "user_id": user["_id"] if user else None, "status": "open", "resolution": None,
         "auto": auto, "created_at": now(), "updated_at": now()}
    db().tickets.insert_one(t)
    audit("ticket.create", "ticket", t["_id"], after={"type": type_}, actor=user)
    return t


# ---------- images ----------
def owned_image(url, owner_id):
    """True if `url` is an image this user uploaded (local upload, or a signature-verified Cloudinary asset)."""
    if not isinstance(url, str):
        return False
    m = PHOTO_RE.match(url)
    if m:
        return bool(db().files.find_one({"_id": m.group(1), "owner_id": owner_id, "kind": "image"}))
    return bool(db().files.find_one({"url": url, "owner_id": owner_id, "kind": "image", "provider": "cloudinary"}))


def stock_level(stock):
    if stock <= 0:
        return "out"
    return "low" if stock <= settings()["low_stock_threshold"] else "in_stock"


# ---------- stock ledger (append-only) ----------
def log_move(owner_id, type_, qty, product_id=None, inventory_id=None, reason=None, evidence_url=None, order_id=None, actor=None):
    """Record one stock movement. qty is signed (units added to / removed from the balance).
    Product-scoped entries carry the listing's stock as balance_after; inventory-scoped entries carry `available`."""
    bal = None
    if product_id:
        p = db().products.find_one({"_id": product_id})
        if p:
            bal = p["stock"]
            if p.get("source") and not inventory_id:
                inventory_id = p["source"]["inventory_id"]
    elif inventory_id:
        i = db().inventory.find_one({"_id": inventory_id})
        bal = i["available"] if i else None
    a = actor or getattr(g, "user", None)
    db().stock_movements.insert_one({
        "_id": uid(), "at": now(), "owner_id": owner_id, "product_id": product_id, "inventory_id": inventory_id,
        "type": type_, "qty": qty, "balance_after": bal, "reason": reason, "evidence_url": evidence_url,
        "order_id": order_id, "by": a["_id"] if a else "system"})
