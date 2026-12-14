import base64
import io
import logging
import os
import threading
import time
from collections import defaultdict, deque
from typing import Optional

import cv2
import mediapipe as mp
import numpy as np
import tensorflow as tf
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image
from pydantic import BaseModel

from gesture import GestureTracker, classify_hand_gesture

log = logging.getLogger("face")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.environ.get("MODEL_PATH", os.path.join(BASE_DIR, "best_emotion_model.keras"))
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
MAX_IMAGE_CHARS = int(os.environ.get("MAX_IMAGE_CHARS", "1500000"))
CONF_MIN = float(os.environ.get("CONF_MIN", "0.60"))
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "90"))
_hits = defaultdict(deque)     


def too_many_requests(key: str) -> bool:
    """Ventana deslizante de 60 s en memoria (suficiente para un solo contenedor)."""
    now = time.monotonic()
    q = _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_LIMIT_PER_MIN:
        return True
    q.append(now)
    if len(_hits) > 5000:         
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            _hits.pop(k, None)
    return False

EMOTIONS = ["angry", "fear", "happy", "sad", "surprise"]
IMG_SIZE = 48

app = FastAPI(title="Amaris · Rostro y gesto")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

model = tf.keras.models.load_model(MODEL_PATH)
face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

hands_detector = None
try:
    hands_detector = mp.solutions.hands.Hands(
        static_image_mode=True, max_num_hands=1,
        min_detection_confidence=0.6, min_tracking_confidence=0.5,
    )
except Exception as e:    
    log.warning("MediaPipe no pudo inicializar (%s). El gesto de auxilio queda desactivado.", e)

tracker = GestureTracker()

_infer_lock = threading.Lock()

def decode_image(b64: str) -> np.ndarray:
    """Base64 (con o sin 'data:image/jpeg;base64,') → arreglo BGR."""
    if "," in b64:
        b64 = b64.split(",", 1)[1]
    pil = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


def predict_emotion(bgr: np.ndarray):
    """Detecta el rostro más grande y devuelve emoción + probabilidades (o None)."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    faces = face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))
    if len(faces) == 0:
        return None
    x, y, w, h = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)[0]
    face = cv2.resize(gray[y:y + h, x:x + w], (IMG_SIZE, IMG_SIZE))
    inp = (face.astype("float32") / 255.0).reshape(1, IMG_SIZE, IMG_SIZE, 1)
    probs = model.predict(inp, verbose=0)[0]
    idx = int(np.argmax(probs))
    return {
        "emotion": EMOTIONS[idx],
        "confidence": float(probs[idx]),
        "all_probs": {EMOTIONS[i]: float(probs[i]) for i in range(len(EMOTIONS))},
    }


def detect_gesture(bgr: np.ndarray):
    """Devuelve el gesto visto en este fotograma ('open_thumb_in', 'fist_over_thumb' o None)."""
    if hands_detector is None:
        return None
    result = hands_detector.process(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    if not result.multi_hand_landmarks:
        return None
    return classify_hand_gesture(result.multi_hand_landmarks[0].landmark)


class PredictRequest(BaseModel):
    image: str                       # base64
    session: Optional[str] = None    # identifica a la usuaria para el gesto de dos pasos


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "face",
        "model": os.path.basename(MODEL_PATH),
        "gesture_enabled": hands_detector is not None,
    }


@app.post("/predict")
def predict(req: PredictRequest, request: Request):
    client = request.client.host if request.client else "desconocido"
    key = (req.session or "")[:64] or f"ip:{client}"
    if too_many_requests(key):
        raise HTTPException(status_code=429, detail="Demasiadas peticiones; espera un momento")
    if len(req.image) > MAX_IMAGE_CHARS:
        raise HTTPException(status_code=413, detail="La imagen es demasiado grande")
    try:
        bgr = decode_image(req.image)
    except Exception:
        raise HTTPException(status_code=400, detail="Imagen inválida")

    with _infer_lock:
        result = predict_emotion(bgr)
        gesture = detect_gesture(bgr)

    signal_detected = tracker.update(key, gesture) if gesture else False

    response = result or {"emotion": None, "confidence": 0, "all_probs": {}}
    if response["emotion"] and response["confidence"] < CONF_MIN:
        response["candidate"] = response["emotion"]
        response["emotion"] = None
        response["low_confidence"] = True
    response["gesture"] = gesture
    response["signal_detected"] = signal_detected
    return response
