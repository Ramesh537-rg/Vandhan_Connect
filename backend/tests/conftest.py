import io, hmac, hashlib, json, struct, zlib, pytest
from app import create_app


def make_png(w=120, h=120):
    """A real, decodable PNG (uploads are validated by content and dimensions)."""
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x00\x80\x00" * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


PNG = make_png()
PW = "Vandhan@123"


class Client:
    def __init__(self, app): self.c, self.tok = app.test_client(), None
    def req(self, m, url, tok=None, **kw):
        h = {"Authorization": f"Bearer {tok or self.tok}"} if (tok or self.tok) else {}
        r = getattr(self.c, m)(url, headers=h, **kw)
        return r.status_code, (r.get_json(silent=True) if r.is_json else r.data)
    def get(self, u, **k): return self.req("get", u, **k)
    def post(self, u, j=None, **k): return self.req("post", u, json=j if j is not None else {}, **k)
    def put(self, u, j=None, **k): return self.req("put", u, json=j or {}, **k)


@pytest.fixture
def app(tmp_path):
    return create_app({"MONGO_URI": "mongomock://", "UPLOAD_DIR": str(tmp_path), "TESTING": True,
                       "PAYMENT_MODE": "mock", "PAYMENT_WEBHOOK_SECRET": "whsec",
                       "RATE_LIMITS_ENABLED": False})


@pytest.fixture
def api(app): return Client(app)


@pytest.fixture
def w(app, api):
    """World helpers: register users, approve them, make listings."""
    class W: pass
    w = W(); w.app, w.api = app, api
    n = {"i": 0}

    def reg(role, name=None):
        n["i"] += 1
        s, r = api.post("/api/auth/register", {"name": name or f"{role} {n['i']}", "email": f"{role}{n['i']}@x.com",
                                               "password": PW, "phone": f"9{n['i']:09d}", "role": role})
        assert s == 201, r
        return r["token"], r["user"]["id"]
    w.reg = reg

    def staff(role="admin"):
        from app.core import uid, now
        from werkzeug.security import generate_password_hash
        n["i"] += 1
        i = uid()
        app.extensions["db"].users.insert_one({"_id": i, "name": role, "email": f"{role}{n['i']}@x.com", "phone": "9000000000", "role": role,
            "password_hash": generate_password_hash(PW), "status": "active", "language": "en", "addresses": [], "token_version": 0, "failed_logins": 0,
            "created_at": now(), "updated_at": now()})
        s, r = api.post("/api/auth/login", {"email": f"{role}{n['i']}@x.com", "password": PW})
        return r["token"], i
    w.staff = staff
    w.admin, _ = staff("admin")
    w.sysadmin, _ = staff("system_admin")

    def vendor(role):
        t, i = reg(role)
        prof = {"business_name": f"{role} biz", "contact_phone": "9876543210", "address": {"line1": "Main road", "district": "Adilabad", "state": "Telangana", "pincode": "504001"},
                "id_proof_type": "aadhaar", "id_proof_number": "1234 5678 9012"}
        assert api.put("/api/applications/me", prof, tok=t)[0] == 200
        assert api.post("/api/applications/me/submit", tok=t)[0] == 200
        assert api.post(f"/api/admin/applications/{i}/approve", {}, tok=w.admin)[0] == 200
        return t, i
    w.vendor = vendor

    def photo(tok):
        s, r = api.req("post", "/api/uploads/image", tok=tok, data={"file": (io.BytesIO(PNG), "a.png")}, content_type="multipart/form-data")
        assert s == 201, r
        return r["url"]
    w.photo = photo

    def listing(tok, stock=100, price=100, wholesale=True, **extra):
        body = {"name": "Wild honey", "description": "Raw", "category": "honey", "unit": "kg", "retail_price": price, "stock": stock,
                "photos": [photo(tok)], "origin": {"region": "Nallamala", "district": "Nagarkurnool", "state": "Telangana"}, **extra}
        if wholesale: body.update(wholesale_enabled=True, wholesale_price=price * 0.7, moq=10)
        s, p = api.post("/api/vendor/products", body, tok=tok)
        assert s == 201, p
        assert p["status"] == "active", p
        return p["id"]
    w.listing = listing

    def customer():
        t, i = reg("customer")
        s, a = api.post("/api/me/addresses", {"name": "Ravi", "phone": "9876543210", "line1": "12 MG Road", "district": "Hyderabad", "state": "Telangana", "pincode": "500001"}, tok=t)
        assert s == 201
        return t, a["id"]
    w.customer = customer

    def pay(tok, ref):
        """Pays through the demo gateway: server-signed checkout response, then server-side verification."""
        st, gw = api.post(f"/api/payments/{ref}/mock-checkout", tok=tok)
        return (st, gw) if st != 200 else api.post(f"/api/payments/{ref}/verify", gw, tok=tok)

    w.pay = pay

    def partner():
        t, i = reg("delivery_partner")
        assert api.post(f"/api/admin/users/{i}/approve", tok=w.admin)[0] == 200
        return t, i
    w.partner = partner
    return w
