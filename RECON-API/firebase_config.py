# firebase_config.py
import os
import firebase_admin
from firebase_admin import credentials, firestore, auth

SERVICE_ACCOUNT_PATH = os.environ.get(
    "FIREBASE_SERVICE_ACCOUNT", "serviceAccountKey.json"
)

_cred = credentials.Certificate(SERVICE_ACCOUNT_PATH)
firebase_admin.initialize_app(_cred)

db = firestore.client()

firebase_auth = auth