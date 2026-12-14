import os
import json
import base64
import firebase_admin
from firebase_admin import credentials, firestore, auth

SERVICE_ACCOUNT_PATH = os.environ.get(
    "FIREBASE_SERVICE_ACCOUNT", "serviceAccountKey.json"
)


def _load_credentials():
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw:
        if not raw.startswith("{"):
            raw = base64.b64decode(raw).decode("utf-8")
        return credentials.Certificate(json.loads(raw))
    if not os.path.exists(SERVICE_ACCOUNT_PATH):
        raise RuntimeError(
            f"No se encontró la llave de Firebase en '{SERVICE_ACCOUNT_PATH}'. "
            "Móntala como archivo o define FIREBASE_SERVICE_ACCOUNT_JSON."
        )
    return credentials.Certificate(SERVICE_ACCOUNT_PATH)


firebase_admin.initialize_app(_load_credentials())

db = firestore.client()

firebase_auth = auth