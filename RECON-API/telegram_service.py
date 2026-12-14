import os
import time
import threading
import requests

BOT_TOKEN    = os.environ.get("TELEGRAM_BOT_TOKEN")
BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME")

_API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}" if BOT_TOKEN else None
_configured = bool(BOT_TOKEN and BOT_USERNAME)

if not _configured:
    print("⚠  TELEGRAM_BOT_TOKEN / TELEGRAM_BOT_USERNAME no configurados. "
          "El registro y los contactos funcionan igual, pero no se podrán "
          "enviar alertas por Telegram hasta que configures el bot.")


def is_configured() -> bool:
    return _configured


def build_start_link(uid: str, contact_id: str) -> str:
    """Link único que el contacto debe abrir UNA VEZ para activar las alertas."""
    payload = f"{uid}_{contact_id}"
    return f"https://t.me/{BOT_USERNAME}?start={payload}"


def send_message(chat_id: str, text: str) -> dict:
    if not _configured:
        return {"status": "failed", "error": "Telegram no está configurado (faltan TELEGRAM_BOT_TOKEN/USERNAME)"}
    try:
        res = requests.post(f"{_API_BASE}/sendMessage", json={
            "chat_id": chat_id,
            "text": text,
        }, timeout=10)
        data = res.json()
        if data.get("ok"):
            return {"status": "sent", "message_id": data["result"]["message_id"]}
        return {"status": "failed", "error": data.get("description", "Error desconocido de Telegram")}
    except requests.RequestException as e:
        return {"status": "failed", "error": str(e)}


def _handle_start(payload: str, chat_id: int):
    """payload viene como '<uid>_<contactId>'. Guarda el chat_id en Firestore."""
    import firestore_service as fs  

    if "_" not in payload:
        return
    uid, contact_id = payload.split("_", 1)
    try:
        fs.link_telegram_chat_id(uid, contact_id, str(chat_id))
        send_message(chat_id,
            "✅ Has sido registrado como contacto de emergencia.\n\n"
            "Si la persona que te agregó activa una alerta, recibirás "
            "un mensaje aquí mismo con su ubicación. Gracias por estar pendiente.")
        print(f"✅ Telegram vinculado: contacto {contact_id} de {uid} → chat_id {chat_id}")
    except Exception as e:
        print(f"❌ Error vinculando chat_id de Telegram: {e}")


def _poll_loop():
    offset = 0
    print("📡 Telegram: escuchando activaciones (/start) en segundo plano...")
    while True:
        try:
            res = requests.get(f"{_API_BASE}/getUpdates", params={
                "offset": offset, "timeout": 25,
            }, timeout=30)
            data = res.json()
            for update in data.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                text = msg.get("text", "")
                chat_id = msg.get("chat", {}).get("id")
                if text.startswith("/start") and chat_id:
                    parts = text.split(maxsplit=1)
                    if len(parts) == 2:
                        _handle_start(parts[1].strip(), chat_id)
        except requests.RequestException:
            time.sleep(3)   
        except Exception as e:
            print(f"⚠  Error en el polling de Telegram: {e}")
            time.sleep(3)


def start_polling_in_background():
    """Llamar una vez al arrancar el servidor (ver main.py, evento startup)."""
    if not _configured:
        return
    thread = threading.Thread(target=_poll_loop, daemon=True)
    thread.start()