import os
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from firebase_config import firebase_auth
import firestore_service as fs
import telegram_service

ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]

@asynccontextmanager
async def lifespan(_app):
    telegram_service.start_polling_in_background()
    yield


app = FastAPI(title="Amaris · API principal", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_current_uid(authorization: Optional[str] = Header(None)) -> str:
    """Valida el header  Authorization: Bearer <idToken>  y devuelve el uid. 401 si falla."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Falta el token de autenticación")
    try:
        return firebase_auth.verify_id_token(authorization.split(" ", 1)[1])["uid"]
    except Exception:
        raise HTTPException(status_code=401, detail="Token inválido o expirado")

class AlertRequest(BaseModel):
    lat: Optional[float] = None      
    lng: Optional[float] = None     
    kind: Optional[str] = "sos"     

class RegisterProfileRequest(BaseModel):
    name: str
    email: str


class EmergencyContactRequest(BaseModel):
    name: str
    relationship: str


class AlertMessageRequest(BaseModel):
    message: str = Field(..., max_length=300)


class ChatMessageIn(BaseModel):
    sender: str
    text: str = Field(..., max_length=4000)


class AppendMessagesRequest(BaseModel):
    messages: List[ChatMessageIn]


class NewConversationRequest(BaseModel):
    sessionId: Optional[str] = Field(None, max_length=100)



@app.get("/health")
def health():
    return {"status": "ok", "service": "api", "cors_origins": ALLOWED_ORIGINS}


@app.post("/register")
def register(req: RegisterProfileRequest, uid: str = Depends(get_current_uid)):
    fs.create_user_profile(uid, req.name, req.email)
    return {"status": "ok", "uid": uid}


@app.post("/contacts")
def add_contact(req: EmergencyContactRequest, uid: str = Depends(get_current_uid)):
    contact = fs.add_emergency_contact(uid, req.name, req.relationship)
    contact["telegram_link"] = telegram_service.build_start_link(uid, contact["id"])
    return contact


@app.get("/contacts/{contact_id}/telegram-link")
def get_telegram_link(contact_id: str, uid: str = Depends(get_current_uid)):
    return {"telegram_link": telegram_service.build_start_link(uid, contact_id)}


@app.get("/contacts")
def get_contacts(uid: str = Depends(get_current_uid)):
    contacts = fs.list_emergency_contacts(uid)
    for c in contacts:
        c["telegram_link"] = telegram_service.build_start_link(uid, c["id"])
        c["linked"] = bool(c.get("telegramChatId"))
    return contacts


@app.delete("/contacts/{contact_id}")
def remove_contact(contact_id: str, uid: str = Depends(get_current_uid)):
    fs.delete_emergency_contact(uid, contact_id)
    return {"status": "deleted"}

@app.get("/conversations")
def list_conversations(uid: str = Depends(get_current_uid)):
    return fs.list_conversations(uid)


@app.post("/conversations")
def create_conversation(req: NewConversationRequest, uid: str = Depends(get_current_uid)):
    return fs.create_conversation(uid, req.sessionId)


@app.get("/conversations/{conv_id}/messages")
def get_conversation(conv_id: str, uid: str = Depends(get_current_uid)):
    conv = fs.get_conversation(uid, conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    return conv


@app.post("/conversations/{conv_id}/messages")
def append_messages(conv_id: str, req: AppendMessagesRequest, uid: str = Depends(get_current_uid)):
    if any(m.sender not in ("user", "bot") for m in req.messages):
        raise HTTPException(status_code=422, detail="sender debe ser 'user' o 'bot'")
    ok = fs.append_conversation_messages(
        uid, conv_id, [{"sender": m.sender, "text": m.text} for m in req.messages]
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    return {"status": "ok", "saved": len(req.messages)}


@app.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: str, uid: str = Depends(get_current_uid)):
    fs.delete_conversation(uid, conv_id)
    return {"status": "deleted"}


@app.get("/profile")
def get_profile(uid: str = Depends(get_current_uid)):
    return fs.get_user_profile(uid) or {}


@app.put("/profile/alert-message")
def set_alert_message(req: AlertMessageRequest, uid: str = Depends(get_current_uid)):
    fs.update_alert_message(uid, req.message)
    return {"status": "ok", "message": req.message}


@app.post("/alert/trigger")
def trigger_alert_manual(req: AlertRequest, uid: str = Depends(get_current_uid)):
    alert_type = "crisis" if req.kind == "crisis" else "manual"
    return _fire_emergency_alert(uid, alert_type=alert_type, lat=req.lat, lng=req.lng)


def _location_line(maps_link: str) -> str:
    if maps_link:
        return f"\n\n📍 Ubicación: {maps_link}"
    return ("\n\n📍 Ubicación: no disponible (la usuaria no compartió el permiso de ubicación "
            "o su dispositivo no pudo obtenerla). Intenta comunicarte con ella.")


def _display_name(uid: str, profile: dict) -> str:
    """Nombre de la usuaria: perfil de Firestore; si falta, el nombre de su cuenta; si no, su correo."""
    if (profile.get("name") or "").strip():
        return profile["name"].strip()
    try:
        u = firebase_auth.get_user(uid)
        if (u.display_name or "").strip():
            return u.display_name.strip()
        if u.email:
            return u.email.split("@")[0]
    except Exception:
        pass
    return "Una usuaria"


def _build_alert_text(user_name: str, custom_message: str, maps_link: str,
                      alert_type: str = "manual") -> str:
    if alert_type == "crisis":
        text = (f"💜 AVISO DE ACOMPAÑAMIENTO\n\n{user_name} expresó que está pasando por un momento muy "
                f"difícil emocionalmente y pidió que te avisáramos. Por favor comunícate con ella ahora "
                f"(llámala o ve a verla). Si hay riesgo inmediato, llama a la Línea 123. "
                f"También existe la Línea 106 de orientación en salud mental.")
        return text + _location_line(maps_link)
    body = (custom_message or "").strip() or (
        f"{user_name} activó una señal de auxilio a través de la plataforma "
        f"y podría necesitar ayuda urgente. Por favor intenta contactarla ahora mismo."
    )
    text = f"🆘 ALERTA DE EMERGENCIA\nDe: {user_name}\n\n{body}"
    return text + _location_line(maps_link)


def _fire_emergency_alert(uid: str, alert_type: str,
                           lat: float = None, lng: float = None,
                           emotion_context: dict = None):
    profile = fs.get_user_profile(uid) or {}
    user_name = _display_name(uid, profile)
    contacts = fs.list_emergency_contacts(uid)

    if not contacts:
        return {"signal_detected": True, "alert_sent": False,
                "reason": "No hay contactos de emergencia registrados"}

    maps_link = f"https://maps.google.com/?q={lat},{lng}" if lat is not None and lng is not None else None
    text = _build_alert_text(user_name, profile.get("alertMessage"), maps_link, alert_type)

    results = []
    any_sent = False
    for c in contacts:
        chat_id = c.get("telegramChatId")
        if not chat_id:
            results.append({"contact": c["name"], "status": "failed",
                             "error": "Contacto no ha activado el bot de Telegram todavía"})
            continue
        r = telegram_service.send_message(chat_id, text)
        r["contact"] = c["name"]
        if r.get("status") == "sent":
            any_sent = True
        results.append(r)

    fs.log_alert(uid, user_name, alert_type, results, emotion_context)
    return {"signal_detected": True, "alert_sent": any_sent, "contacts_notified": results}