"""Runs the API in-process with an in-memory database, seeded with the demo data (for the browser test only)."""
import os, sys, tempfile

upload_dir = os.path.join(tempfile.gettempdir(), "vc_e2e_uploads")
os.makedirs(upload_dir, exist_ok=True)
app_origin = os.environ.get("VC_APP_ORIGIN", "http://127.0.0.1:5173")
os.environ.update({"MONGO_URI": "mongomock://", "UPLOAD_DIR": upload_dir, "PAYMENT_MODE": "mock",
                   "CORS_ORIGINS": app_origin, "SYSADMIN_EMAIL": "", "SYSADMIN_PASSWORD": ""})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
os.chdir(os.path.join(os.path.dirname(__file__), "..", "backend"))
import seed  # seeds demo data into the in-memory database at import
seed.app.run(host="127.0.0.1", port=int(os.environ.get("VC_API_PORT", "5000")), debug=False, threaded=True)
