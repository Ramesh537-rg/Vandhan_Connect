import os, uuid
import pymongo
from flask import Flask, jsonify, request, g
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from .core import ApiError, uid, now, hash_password


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-secret-change-me-please-32-bytes-long"),
        MONGO_URI=os.getenv("MONGO_URI", "mongodb://localhost:27017/vandhan"),
        UPLOAD_DIR=os.getenv("UPLOAD_DIR", "/tmp/vandhan_uploads"),
        PAYMENT_MODE=os.getenv("PAYMENT_MODE", "mock"),
        PAYMENT_WEBHOOK_SECRET=os.getenv("PAYMENT_WEBHOOK_SECRET", "dev-webhook-secret"),
        PAYMENT_KEY_ID=os.getenv("PAYMENT_KEY_ID", "rzp_test_vandhan_demo"),
        PAYMENT_KEY_SECRET=os.getenv("PAYMENT_KEY_SECRET", "dev-key-secret"),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        CORS_ORIGINS=os.getenv("CORS_ORIGINS", "http://localhost:5173"),
        RATE_LIMITS_ENABLED=os.getenv("RATE_LIMITS_ENABLED", "1") == "1",
        HSTS_ENABLED=os.getenv("HSTS_ENABLED", "0") == "1",
        CLOUDINARY_CLOUD_NAME=os.getenv("CLOUDINARY_CLOUD_NAME"), CLOUDINARY_API_KEY=os.getenv("CLOUDINARY_API_KEY"),
        CLOUDINARY_API_SECRET=os.getenv("CLOUDINARY_API_SECRET"))
    app.config.update(config or {})
    if app.config["MONGO_URI"].startswith("mongomock"):
        import mongomock
        client = mongomock.MongoClient()
    else:
        client = pymongo.MongoClient(app.config["MONGO_URI"])
    db = client.get_database(app.config.get("DB_NAME", "vandhan"))
    app.extensions["db"] = db
    CORS(app, origins=app.config["CORS_ORIGINS"].split(","))
    _indexes(db)
    _migrate_legacy_product_statuses(db)

    from . import routes_auth, routes_catalog, routes_orders, routes_admin, routes_notify
    for m in (routes_auth, routes_catalog, routes_orders, routes_admin, routes_notify):
        app.register_blueprint(m.bp)

    @app.get("/api/health")
    def health(): return jsonify({"status": "ok"})

    @app.get("/api/ready")
    def ready():
        """Readiness: the API can reach MongoDB. Use this for load balancer and container health checks."""
        try:
            db.command("ping")
        except Exception:
            return jsonify({"status": "unavailable"}), 503
        return jsonify({"status": "ready"})

    @app.before_request
    def _request_id():
        g.request_id = (request.headers.get("X-Request-Id") or "")[:64] or uuid.uuid4().hex

    @app.after_request
    def _security_headers(resp):
        resp.headers["X-Request-Id"] = g.get("request_id", "")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(self)")
        if app.config.get("HSTS_ENABLED"):
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return resp

    @app.errorhandler(ApiError)
    def api_error(e):
        return jsonify({"error": {"code": e.code, "message": e.message, "details": e.details}}), e.status

    @app.errorhandler(HTTPException)
    def http_error(e):
        return jsonify({"error": {"code": e.name.lower().replace(" ", "_"), "message": e.description}}), e.code

    @app.errorhandler(Exception)
    def crash(e):
        app.logger.exception(e)
        return jsonify({"error": {"code": "server_error", "message": "Something went wrong. Please try again."}}), 500

    _bootstrap_system_admin(app, db)
    return app


def _indexes(db):
    db.users.create_index("email", unique=True)
    db.order_messages.create_index([("order_id", 1), ("created_at", -1)])
    for coll, keys in (("products", ["status", "vendor_id", "category"]), ("orders", ["buyer_id", "vendor_id", "status", "delivery.partner_id"]),
                       ("audit", ["at", "entity_id"]), ("tickets", ["status", "user_id"]),
                       ("stock_movements", ["owner_id", "product_id", "inventory_id", "at"]), ("inventory", ["dealer_id"])):
        for k in keys: db[coll].create_index(k)


def _migrate_legacy_product_statuses(db):
    timestamp = now()
    db.products.update_many(
        {"status": "pending_review", "stock": {"$gt": 0}},
        {"$set": {"status": "active", "updated_at": timestamp}}
    )
    db.products.update_many(
        {
            "status": "pending_review",
            "$or": [{"stock": {"$lte": 0}}, {"stock": {"$exists": False}}]
        },
        {"$set": {"status": "out_of_stock", "updated_at": timestamp}}
    )


def _bootstrap_system_admin(app, db):
    email, pw = os.getenv("SYSADMIN_EMAIL"), os.getenv("SYSADMIN_PASSWORD")
    if email and pw and not db.users.find_one({"email": email.lower()}):
        db.users.insert_one({"_id": uid(), "name": "System Admin", "email": email.lower(), "phone": "9000000000", "role": "system_admin",
                             "password_hash": hash_password(pw), "status": "active", "language": "en", "addresses": [],
                             "token_version": 0, "failed_logins": 0, "created_at": now(), "updated_at": now()})
