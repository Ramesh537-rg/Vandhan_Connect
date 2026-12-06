"""Demo data for local development:  python seed.py   (all passwords: Vandhan@123)"""
import io
from app import create_app
from app.core import uid, now
from app.core import hash_password

app = create_app()
PW = "Vandhan@123"


def user(db, role, name, email, status="active", phone="9876543210"):
    if db.users.find_one({"email": email}): return db.users.find_one({"email": email})["_id"]
    i = uid()
    db.users.insert_one({"_id": i, "name": name, "email": email, "phone": phone, "role": role, "password_hash": hash_password(PW),
                         "status": status, "language": "en", "addresses": [], "token_version": 0, "failed_logins": 0, "created_at": now(), "updated_at": now()})
    return i


with app.app_context():
    db = app.extensions["db"]
    user(db, "system_admin", "System Admin", "sysadmin@vandhan.test", phone="9000000001")
    user(db, "admin", "Admin", "admin@vandhan.test", phone="9000000002")
    user(db, "delivery_partner", "Suresh (Delivery)", "partner@vandhan.test", phone="9000000003")
    cid = user(db, "customer", "Ravi Kumar", "customer@vandhan.test", phone="9000000004")
    db.users.update_one({"_id": cid}, {"$set": {"addresses": [{"id": uid(), "label": "Home", "name": "Ravi Kumar", "phone": "9876543210", "line1": "12 MG Road", "district": "Hyderabad", "state": "Telangana", "pincode": "500001"}]}})
    for role, nm, em, biz, dist in (("seller", "Lakshmi", "seller@vandhan.test", "Lakshmi Forest Produce", "Nagarkurnool"), ("dealer", "Venkat", "dealer@vandhan.test", "Venkat Traders", "Hyderabad")):
        i = user(db, role, nm, em, phone="9000000005" if role == "seller" else "9000000006")
        db.applications.update_one({"_id": i}, {"$setOnInsert": {"user_id": i, "role": role, "status": "approved", "history": [], "created_at": now(), "updated_at": now(),
            "profile": {"business_name": biz, "contact_phone": "9876543210", "address": {"line1": "Market Road", "district": dist, "state": "Telangana", "pincode": "500001"},
                        "id_proof_type": "aadhaar", "id_proof_number": "1234 5678 9012", "about": f"{biz} sources directly from forest communities."}}}, upsert=True)
    sid = db.users.find_one({"email": "seller@vandhan.test"})["_id"]
    if not db.products.count_documents({}):
        for name, cat, unit, price, stock in (("Wild forest honey", "honey", "kg", 650, 120), ("Dried tamarind", "tamarind", "kg", 180, 400), ("Mahua flowers", "mahua", "kg", 140, 250), ("Soapnut (reetha)", "soapnut", "kg", 220, 90)):
            pid = uid()
            db.stock_movements.insert_one({"_id": uid(), "at": now(), "owner_id": sid, "product_id": pid, "inventory_id": None, "type": "opening", "qty": stock,
                                           "balance_after": stock, "reason": "Opening stock", "evidence_url": None, "order_id": None, "by": "system"})
            db.products.insert_one({"_id": pid, "currency": "INR", "price_tiers": [], "vendor_id": sid, "vendor_role": "seller", "name": name, "description": f"{name}, collected and sorted by hand.", "category": cat, "unit": unit,
                "retail_price": price, "stock": stock, "photos": [], "origin": {"region": "Nallamala forest", "district": "Nagarkurnool", "state": "Telangana"},
                "wholesale_enabled": True, "wholesale_price": round(price * .8), "moq": 20, "status": "active", "rejection_reason": None,
                "verification": {"status": "unverified", "evidence": []}, "rating_sum": 0, "rating_count": 0, "source": None, "created_at": now(), "updated_at": now()})
    print("Seeded. Logins: sysadmin@/admin@/seller@/dealer@/customer@/partner@vandhan.test  password:", PW)
