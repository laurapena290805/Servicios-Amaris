# firestore_service.py
# ESTRUCTURA EN FIRESTORE:
#
# users/{uid}
#   ├─ name: str
#   ├─ email: str
#   ├─ createdAt: timestamp
#   └─ emergencyContacts/{contactId}   (subcolección)
#        ├─ name: str
#        ├─ phone: str        (formato E.164, ej. +573001234567)
#        ├─ relationship: str
#        ├─ channel: "sms" | "whatsapp"
#        └─ createdAt: timestamp
#
# alerts/{alertId}
#   ├─ userId: str
#   ├─ userName: str
#   ├─ timestamp: timestamp
#   ├─ type: "gesture" | "manual"
#   ├─ contactsNotified: [ {name, phone, channel, status} ]
#   └─ emotionContext: dict | None   (emoción detectada en ese momento, opcional)
#
from datetime import datetime, timezone, timedelta
from firebase_config import db


# ── Perfiles de usuario ────────────────────────────────────────
def create_user_profile(uid: str, name: str, email: str):
    """Crea (o sobreescribe) el documento de perfil de una usuaria recién registrada."""
    db.collection("users").document(uid).set({
        "name": name,
        "email": email,
        "createdAt": datetime.now(timezone.utc),
    }, merge=True)


def get_user_profile(uid: str):
    doc = db.collection("users").document(uid).get()
    return doc.to_dict() if doc.exists else None


def update_alert_message(uid: str, message: str):
    """Guarda el mensaje personalizado que se envía a los contactos
    de emergencia cuando se dispara una alerta."""
    db.collection("users").document(uid).set({
        "alertMessage": message,
    }, merge=True)


# ── Contactos de emergencia ────────────────────────────────────
def add_emergency_contact(uid: str, name: str, relationship: str):
    ref = db.collection("users").document(uid).collection("emergencyContacts").document()
    data = {
        "name": name,
        "relationship": relationship,
        "telegramChatId": None,   
        "createdAt": datetime.now(timezone.utc),
    }
    ref.set(data)
    return {"id": ref.id, **data}


def link_telegram_chat_id(uid: str, contact_id: str, chat_id: str):
    """Se llama cuando el contacto abre su link único y le da Start al bot."""
    db.collection("users").document(uid).collection("emergencyContacts").document(contact_id).set(
        {"telegramChatId": chat_id}, merge=True
    )


def list_emergency_contacts(uid: str):
    docs = db.collection("users").document(uid).collection("emergencyContacts").stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]


def delete_emergency_contact(uid: str, contact_id: str):
    db.collection("users").document(uid).collection("emergencyContacts").document(contact_id).delete()

def log_alert(uid: str, user_name: str, alert_type: str,
              contacts_notified: list, emotion_context: dict | None = None):
    ref = db.collection("alerts").document()
    ref.set({
        "userId": uid,
        "userName": user_name,
        "timestamp": datetime.now(timezone.utc),
        "type": alert_type,
        "contactsNotified": contacts_notified,
        "emotionContext": emotion_context,
    })
    return ref.id


# ── Conversaciones del chat (historial por usuaria) ────────────
def _conv_ref(uid: str, conv_id: str):
    return db.collection("users").document(uid).collection("conversations").document(conv_id)


def create_conversation(uid: str, session_id: str | None = None):
    ref = db.collection("users").document(uid).collection("conversations").document()
    now = datetime.now(timezone.utc)
    sid = session_id or ref.id
    ref.set({"createdAt": now, "updatedAt": now, "messageCount": 0, "sessionId": sid})
    return {"id": ref.id, "createdAt": now.isoformat(), "updatedAt": now.isoformat(),
            "messageCount": 0, "sessionId": sid}


def list_conversations(uid: str, limit: int = 30):
    docs = (db.collection("users").document(uid).collection("conversations")
              .order_by("updatedAt", direction="DESCENDING").limit(limit).stream())
    out = []
    for d in docs:
        data = d.to_dict()
        out.append({
            "id": d.id,
            "createdAt": data["createdAt"].isoformat(),
            "updatedAt": data["updatedAt"].isoformat(),
            "messageCount": data.get("messageCount", 0),
        })
    return out


def get_conversation(uid: str, conv_id: str):
    ref = _conv_ref(uid, conv_id)
    snap = ref.get()
    if not snap.exists:
        return None
    msgs = ref.collection("messages").order_by("createdAt").stream()
    return {
        "id": conv_id,
        "sessionId": snap.to_dict().get("sessionId", conv_id),
        "messages": [
            {"sender": m.to_dict()["sender"], "text": m.to_dict()["text"],
             "createdAt": m.to_dict()["createdAt"].isoformat()}
            for m in msgs
        ],
    }


def append_conversation_messages(uid: str, conv_id: str, messages: list):
    ref = _conv_ref(uid, conv_id)
    snap = ref.get()
    if not snap.exists:
        return False
    base = datetime.now(timezone.utc)
    batch = db.batch()
    for i, m in enumerate(messages):
        batch.set(ref.collection("messages").document(), {
            "sender": m["sender"], "text": m["text"],
            "createdAt": base + timedelta(microseconds=i),
        })
    count = snap.to_dict().get("messageCount", 0) + len(messages)
    batch.update(ref, {"updatedAt": base, "messageCount": count})
    batch.commit()
    return True


def delete_conversation(uid: str, conv_id: str):
    ref = _conv_ref(uid, conv_id)
    for m in ref.collection("messages").stream():
        m.reference.delete()
    ref.delete()