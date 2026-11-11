import io, base64, tempfile, os
import numpy as np
import librosa
import tensorflow as tf
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pydub import AudioSegment
import pydub
pydub.AudioSegment.converter  = r"ffmpeg.exe"
pydub.AudioSegment.ffprobe    = r"ffprobe.exe"

app = FastAPI(title="Voice Emotion API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

EMOTIONS    = ['angry', 'fear', 'happy', 'sad', 'surprise']
MODEL_PATH  = 'best_voice_emotion_model.keras'
SAMPLE_RATE = 22050
DURATION    = 3
N_MFCC      = 40

model = tf.keras.models.load_model(MODEL_PATH)
mean  = np.load('voice_scaler_mean.npy')
std   = np.load('voice_scaler_std.npy')

def webm_to_wav_bytes(audio_bytes: bytes) -> bytes:
    """Convierte cualquier formato (WebM, OGG, MP4) a WAV en memoria."""
    audio = AudioSegment.from_file(io.BytesIO(audio_bytes))
    audio = audio.set_frame_rate(SAMPLE_RATE).set_channels(1)
    buf = io.BytesIO()
    audio.export(buf, format='wav')
    buf.seek(0)
    return buf.read()


def extract_features(y, sr):
    target_len = SAMPLE_RATE * DURATION
    if len(y) < target_len:
        y = np.pad(y, (0, target_len - len(y)))
    else:
        y = y[:target_len]

    mfcc   = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=N_MFCC)
    chroma = librosa.feature.chroma_stft(y=y, sr=sr)
    mel    = librosa.feature.melspectrogram(y=y, sr=sr, n_mels=64)
    mel_db = librosa.power_to_db(mel, ref=np.max)

    return np.concatenate([
        mfcc.mean(axis=1),   mfcc.std(axis=1),
        chroma.mean(axis=1), chroma.std(axis=1),
        mel_db.mean(axis=1), mel_db.std(axis=1),
    ])


def predict_emotion(audio_bytes: bytes):
    try:
        wav_bytes = webm_to_wav_bytes(audio_bytes)
    except Exception as e:
        print(f'[convert] Error: {e}')
        return None
    
    y, sr = librosa.load(io.BytesIO(wav_bytes), sr=SAMPLE_RATE, duration=DURATION)

    if np.abs(y).max() < 0.01:
        return None

    feat = extract_features(y, sr)
    feat = (feat - mean) / std
    feat = feat.reshape(1, -1)

    probs     = model.predict(feat, verbose=0)[0]
    idx       = int(np.argmax(probs))
    all_probs = {EMOTIONS[i]: float(probs[i]) for i in range(len(EMOTIONS))}

    return {
        "emotion":    EMOTIONS[idx],
        "confidence": float(probs[idx]),
        "all_probs":  all_probs,
    }

class PredictRequest(BaseModel):
    audio: str  

@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_PATH}

@app.post("/predict")
def predict(req: PredictRequest):
    b64 = req.audio
    if "," in b64:
        b64 = b64.split(",", 1)[1]
    audio_bytes = base64.b64decode(b64)

    result = predict_emotion(audio_bytes)

    if result is None:
        return {"emotion": None, "confidence": 0, "all_probs": {}}

    return result