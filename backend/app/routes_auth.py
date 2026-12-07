"""Registration, login, profile, addresses, seller/dealer applications, uploads."""
import os, time, hmac, hashlib
from flask import Blueprint, request, g, jsonify, send_from_directory, current_app
from pymongo.errors import DuplicateKeyError
from .core import *

bp = Blueprint("auth", __name__, url_prefix="/api")


def public_user(u):
    r = out(u, drop=("password_hash", "token_version", "failed_logins", "locked_until", "delivery_location"))
    if u["role"] in ("seller", "dealer", "delivery_partner"):
        a = db().applications.find_one({"_id": u["_id"]})
        r["application_status"] = a["status"] if a else None
    r["approved"] = is_approved(u)
    return r


def check_password(pw):
    if not isinstance(pw, str) or len(pw) < 8 or not any(c.isalpha() for c in pw) or not any(c.isdigit() for c in pw):
        raise ApiError(422, "validation_error", "password: use at least 8 characters with a letter and a number",
                       {"password": "weak"})
    if len(pw.encode()) > 72:
        raise ApiError(422, "validation_error", "password: use at most 72 bytes", {"password": "too_long"})
    return pw


@bp.post("/auth/register")
def register():
    d = body()
    role = text(d, "role", required=False, choices=SELF_REGISTER, default="customer")
    email = text(d, "email", max=120).lower()
    if not EMAIL_RE.match(email):
        raise ApiError(422, "validation_error", "email: enter a valid email address", {"email": "invalid"})
    ph = phone(d)
    if db().users.find_one({"phone": ph}):
        raise ApiError(409, "phone_taken", "An account with this mobile number already exists.", {"phone": "taken"})
    u = {"_id": uid(), "name": text(d, "name", min=2, max=80), "email": email, "phone": ph,
         "password_hash": hash_password(check_password(d.get("password"))), "role": role,
         "status": "active" if role == "customer" else "pending_verification", "language": "en",
         "addresses": [], "token_version": 0, "failed_logins": 0, "created_at": now(), "updated_at": now()}
    try:
        db().users.insert_one(u)
    except DuplicateKeyError:
        raise ApiError(409, "email_taken", "An account with this email already exists.")
    if role in ("seller", "dealer"):
        db().applications.insert_one({"_id": u["_id"], "user_id": u["_id"], "role": role, "status": "draft",
                                      "profile": {}, "history": [], "created_at": now(), "updated_at": now()})
    elif role == "delivery_partner":
        db().applications.insert_one({"_id": u["_id"], "user_id": u["_id"], "role": role, "status": "submitted",
                                      "profile": {}, "history": [], "created_at": now(), "updated_at": now()})
    audit("user.register", "user", u["_id"], after={"role": role, "status": u["status"]}, actor=u)
    return jsonify({"token": make_token(u), "user": public_user(u)}), 201


@bp.post("/auth/login")
@rate_limit("login", 10)
def login():
    d = body()
    ident = str(d.get("identifier") or d.get("email") or d.get("phone") or "").strip()
    if "@" in ident:
        if not EMAIL_RE.match(ident.lower()): raise ApiError(422, "validation_error", "identifier: enter a valid email or mobile number", {"identifier": "invalid"})
        u = db().users.find_one({"email": ident.lower()})
    else:
        ph = normalize_phone(ident)
        if not ph: raise ApiError(422, "validation_error", "identifier: enter a valid email or 10-digit mobile number", {"identifier": "invalid"})
        matches = list(db().users.find({"phone": ph}).limit(2))
        if len(matches) > 1: raise ApiError(409, "ambiguous", "Several accounts use this number. Log in with your email instead.")
        u = matches[0] if matches else None
    s = settings()
    if u and u.get("locked_until") and u["locked_until"] > now():
        raise ApiError(429, "locked", "Too many failed attempts. Try again later.")
    if not u or not verify_password(u["password_hash"], str(d.get("password", ""))):
        if u:
            n = u.get("failed_logins", 0) + 1
            upd = {"failed_logins": n}
            if n >= s["max_failed_logins"]:
                upd = {"failed_logins": 0, "locked_until": ago(minutes=-s["lockout_minutes"])}
                audit("user.lockout", "user", u["_id"], actor=u)
            db().users.update_one({"_id": u["_id"]}, {"$set": upd})
        raise ApiError(401, "bad_credentials", "Email or password is incorrect.")
    if u["status"] in INACTIVE:
        raise ApiError(403, "account_inactive", f"This account is {u['status']}.")
    upd = {"failed_logins": 0, "locked_until": None}
    if not u["password_hash"].startswith("$2"):  # older hash: upgrade to bcrypt now that the password is known
        upd["password_hash"] = hash_password(str(d.get("password", "")))
    db().users.update_one({"_id": u["_id"]}, {"$set": upd})
    return jsonify({"token": make_token(u), "user": public_user(u)})


@bp.get("/me")
@auth()
def me():
    return jsonify(public_user(g.user))


@bp.put("/me")
@auth()
def update_me():
    d = body()
    upd = {}
    if "name" in d: upd["name"] = text(d, "name", min=2, max=80)
    if "phone" in d: upd["phone"] = phone(d)
    if "language" in d: upd["language"] = text(d, "language", choices=LANGUAGES)
    if upd:
        upd["updated_at"] = now()
        db().users.update_one({"_id": g.user["_id"]}, {"$set": upd})
    return jsonify(public_user(db().users.find_one({"_id": g.user["_id"]})))


@bp.post("/me/password")
@auth()
def change_password():
    d = body()
    if not verify_password(g.user["password_hash"], str(d.get("current", ""))):
        raise ApiError(403, "bad_credentials", "Current password is incorrect.")
    db().users.update_one({"_id": g.user["_id"]}, {"$set": {
        "password_hash": hash_password(check_password(d.get("new"))), "updated_at": now()},
        "$inc": {"token_version": 1}})
    audit("user.password_change", "user", g.user["_id"])
    return jsonify({"token": make_token(db().users.find_one({"_id": g.user["_id"]}))})


@bp.post("/me/role-upgrade")
@auth(roles=("customer",))
def role_upgrade():
    """A customer asks to become a seller or a dealer. Admin approval is still required, and an account never holds two roles."""
    role, u = text(body(), "role", choices=("seller", "dealer")), g.user
    open_orders = db().orders.count_documents({"buyer_id": u["_id"], "status": {"$in": ["pending_payment", "confirmed", "preparing", "ready_for_pickup", "in_transit"]}})
    if open_orders:
        raise ApiError(409, "open_orders", "Finish or cancel your open orders before changing your account type.")
    try:
        db().applications.insert_one({"_id": u["_id"], "user_id": u["_id"], "role": role, "status": "draft", "profile": {}, "history": [],
                                      "created_at": now(), "updated_at": now()})
    except DuplicateKeyError:
        raise ApiError(409, "already_applied", "You already have an application.")
    db().users.update_one({"_id": u["_id"]}, {"$set": {"role": role, "status": "pending_verification", "updated_at": now()}})
    db().carts.delete_one({"_id": u["_id"]})
    audit("user.role_upgrade", "user", u["_id"], before={"role": "customer"}, after={"role": role, "status": "pending_verification"})
    return jsonify(public_user(db().users.find_one({"_id": u["_id"]})))


# ---------- addresses (data only the owner sees) ----------
def _address(d):
    location = d.get("location")
    if location is not None:
        if not isinstance(location, dict):
            raise ApiError(422, "validation_error", "location: provide latitude and longitude", {"location": "invalid"})
        latitude = coordinate(location, "latitude", -90, 90, required=False)
        longitude = coordinate(location, "longitude", -180, 180, required=False)
        if (latitude is None) != (longitude is None):
            raise ApiError(422, "validation_error", "location: provide both coordinates", {"location": "incomplete"})
        location = {"latitude": latitude, "longitude": longitude} if latitude is not None else None
    return {"label": text(d, "label", required=False, max=30, default="Home"), "name": text(d, "name", min=2, max=80),
            "phone": phone(d), "line1": text(d, "line1", min=3, max=160), "district": text(d, "district", max=60),
            "state": text(d, "state", max=60), "pincode": pincode(d), **({"location": location} if location else {})}


@bp.post("/me/addresses")
@auth(roles=("customer", "dealer"))
def add_address():
    a = {"id": uid(), **_address(body())}
    db().users.update_one({"_id": g.user["_id"]}, {"$push": {"addresses": a}})
    return jsonify(a), 201


@bp.put("/me/addresses/<aid>")
@auth(roles=("customer", "dealer"))
def edit_address(aid):
    a = {"id": aid, **_address(body())}
    r = db().users.update_one({"_id": g.user["_id"], "addresses.id": aid}, {"$set": {"addresses.$": a}})
    if not r.matched_count:
        raise ApiError(404, "not_found", "Address not found.")
    return jsonify(a)


@bp.delete("/me/addresses/<aid>")
@auth(roles=("customer", "dealer"))
def del_address(aid):
    db().users.update_one({"_id": g.user["_id"]}, {"$pull": {"addresses": {"id": aid}}})
    return jsonify({"deleted": True})


# ---------- seller / dealer application ----------
REQUIRED_PROFILE = ("business_name", "contact_phone", "address", "id_proof_type", "id_proof_number")


def _profile(d):
    addr = d.get("address") if isinstance(d.get("address"), dict) else {}
    p = {"business_name": text(d, "business_name", min=2, max=100), "contact_phone": phone(d, "contact_phone"),
         "address": {"line1": text(addr, "line1", min=3, max=160), "district": text(addr, "district", max=60),
                     "state": text(addr, "state", max=60), "pincode": pincode(addr)},
         "id_proof_type": text(d, "id_proof_type", choices=("aadhaar", "pan", "voter_id", "driving_licence")),
         "id_proof_number": text(d, "id_proof_number", min=4, max=30),
         "licence_number": text(d, "licence_number", required=False, max=60),
         "gst_number": text(d, "gst_number", required=False, max=20),
         "about": text(d, "about", required=False, max=500),
         "service_area": text(d, "service_area", required=False, max=200),
         "document_ids": [x for x in d.get("document_ids", []) if isinstance(x, str)][:5]}
    for fid in p["document_ids"]:
        if not db().files.find_one({"_id": fid, "owner_id": g.user["_id"], "kind": "document"}):
            raise ApiError(422, "validation_error", "document_ids: unknown document", {"document_ids": "unknown"})
    return p


@bp.get("/applications/me")
@auth(roles=("seller", "dealer"))
def my_application():
    return jsonify(out(db().applications.find_one({"_id": g.user["_id"]})))


@bp.put("/applications/me")
@auth(roles=("seller", "dealer"))
def save_application():
    a = db().applications.find_one({"_id": g.user["_id"]})
    if a["status"] not in ("draft", "rejected"):
        raise ApiError(409, "locked", "A submitted or approved application cannot be edited.")
    db().applications.update_one({"_id": a["_id"]}, {"$set": {"profile": _profile(body()), "status": "draft",
                                                              "updated_at": now()}})
    return jsonify(out(db().applications.find_one({"_id": a["_id"]})))


@bp.post("/applications/me/submit")
@auth(roles=("seller", "dealer"))
def submit_application():
    a = db().applications.find_one({"_id": g.user["_id"]})
    if a["status"] != "draft":
        raise ApiError(409, "locked", "Only draft applications can be submitted.")
    missing = [k for k in REQUIRED_PROFILE if not a["profile"].get(k)]
    if missing:
        raise ApiError(422, "incomplete_profile", "Complete your profile first: " + ", ".join(missing))
    db().applications.update_one({"_id": a["_id"]}, {"$set": {"status": "submitted", "updated_at": now()},
                                 "$push": {"history": {"status": "submitted", "at": now(), "by": g.user["_id"]}}})
    audit("application.submit", "application", a["_id"], before={"status": "draft"}, after={"status": "submitted"})
    return jsonify(out(db().applications.find_one({"_id": a["_id"]})))


# ---------- uploads ----------
def _sniff(b):
    if b[:3] == b"\xff\xd8\xff": return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n": return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return "webp"
    if b[:4] == b"%PDF": return "pdf"
    return None


IMG_MIN, IMG_MAX = 100, 8000  # pixels, each side


def _dims(b, ext):
    """Read width/height from the file header (no image library needed). None if the header is unreadable."""
    try:
        if ext == "png" and b[12:16] == b"IHDR":
            return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
        if ext == "jpg":
            i = 2
            while i + 9 < len(b):
                if b[i] != 0xFF: i += 1; continue
                m = b[i + 1]
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7: i += 2; continue
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
                i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
        if ext == "webp":
            c = b[12:16]
            if c == b"VP8 ": return int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF
            if c == b"VP8L":
                x = int.from_bytes(b[21:25], "little")
                return (x & 0x3FFF) + 1, ((x >> 14) & 0x3FFF) + 1
            if c == b"VP8X": return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1
    except (IndexError, ValueError):
        pass
    return None


def _save(kind):
    f = request.files.get("file")
    if not f:
        raise ApiError(422, "validation_error", "file: choose a file to upload")
    data = f.read()
    ext = _sniff(data)  # content decides the type; filename and browser MIME type are ignored
    if not ext or (kind == "image" and ext == "pdf"):
        raise ApiError(415, "unsupported_file", "Upload a JPG, PNG or WebP image" + (" or a PDF." if kind == "document" else "."))
    if ext != "pdf":
        wh = _dims(data, ext)
        if not wh:
            raise ApiError(415, "unsupported_file", "This image could not be read. Upload a different file.")
        if min(wh) < IMG_MIN or max(wh) > IMG_MAX:
            raise ApiError(422, "image_dimensions", f"Image sides must be between {IMG_MIN} and {IMG_MAX} pixels.")
    fid = uid()
    folder = os.path.join(current_app.config["UPLOAD_DIR"], "public" if kind == "image" else "private")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{fid}.{ext}"), "wb") as fh:
        fh.write(data)
    db().files.insert_one({"_id": fid, "owner_id": g.user["_id"], "kind": kind, "ext": ext, "size": len(data),
                           "created_at": now()})
    return fid, ext


@bp.post("/uploads/image")
@rate_limit("upload", 30)
@auth()
def upload_image():
    fid, ext = _save("image")
    return jsonify({"id": fid, "url": f"/api/uploads/{fid}.{ext}"}), 201


def _cloud():
    c = current_app.config
    return c.get("CLOUDINARY_CLOUD_NAME"), c.get("CLOUDINARY_API_KEY"), c.get("CLOUDINARY_API_SECRET")


@bp.post("/uploads/sign")
@rate_limit("upload-sign", 30)
@auth()
def sign_upload():
    """Short-lived signed parameters so the browser can upload straight to Cloudinary. The API secret never leaves the server."""
    cloud, key, secret = _cloud()
    if not (cloud and key and secret):
        raise ApiError(501, "not_configured", "Cloudinary is not configured; use the standard image upload.")
    ts, folder, fmts = int(time.time()), f"vandhan/{g.user['_id']}", "jpg,png,webp"
    sig = hashlib.sha1(f"allowed_formats={fmts}&folder={folder}&timestamp={ts}{secret}".encode()).hexdigest()
    return jsonify({"upload_url": f"https://api.cloudinary.com/v1_1/{cloud}/image/upload", "api_key": key, "timestamp": ts,
                    "folder": folder, "allowed_formats": fmts, "signature": sig, "max_bytes": current_app.config["MAX_CONTENT_LENGTH"]})


@bp.post("/uploads/image/register")
@auth()
def register_cloud_image():
    """Record a finished Cloudinary upload. The upload response is signed with the API secret, so a forged or foreign asset is refused."""
    cloud, key, secret = _cloud()
    if not (cloud and key and secret):
        raise ApiError(501, "not_configured", "Cloudinary is not configured.")
    d = body()
    public_id, url = text(d, "public_id", max=200), text(d, "secure_url", max=500)
    version, size = number(d, "version", integer=True, min=1), number(d, "bytes", integer=True, min=1, max=current_app.config["MAX_CONTENT_LENGTH"])
    fmt = text(d, "format", choices=("jpg", "png", "webp"))
    want = hashlib.sha1(f"public_id={public_id}&version={version}{secret}".encode()).hexdigest()
    ok = hmac.compare_digest(text(d, "signature", max=80), want)
    if not ok or not public_id.startswith(f"vandhan/{g.user['_id']}/") or not url.startswith(f"https://res.cloudinary.com/{cloud}/image/upload/") or public_id not in url:
        raise ApiError(422, "validation_error", "The uploaded image could not be verified.")
    fid = uid()
    db().files.insert_one({"_id": fid, "owner_id": g.user["_id"], "kind": "image", "provider": "cloudinary", "url": url, "public_id": public_id,
                           "ext": fmt, "size": size, "created_at": now()})
    return jsonify({"id": fid, "url": url}), 201


@bp.get("/uploads/<name>")
def get_image(name):
    return send_from_directory(os.path.join(current_app.config["UPLOAD_DIR"], "public"), name)


@bp.post("/uploads/document")
@auth()
def upload_document():
    fid, ext = _save("document")
    return jsonify({"id": fid}), 201


@bp.get("/documents/<fid>")
@auth()
def get_document(fid):
    f = db().files.find_one({"_id": fid, "kind": "document"})
    if not f or (f["owner_id"] != g.user["_id"] and g.user["role"] not in STAFF):
        raise ApiError(404, "not_found", "Document not found.")
    return send_from_directory(os.path.join(current_app.config["UPLOAD_DIR"], "private"), f"{fid}.{f['ext']}")
