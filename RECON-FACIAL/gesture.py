import math
import time

WRIST = 0
FINGER_TIPS = [8, 12, 16, 20]
FINGER_PIPS = [6, 10, 14, 18]
THUMB_TIP = 4
PALM_CENTER = 9                

SIGNAL_WINDOW_SEC = 4.0         
SIGNAL_COOLDOWN_SEC = 15.0     
SESSION_TTL_SEC = 120.0        
MAX_SESSIONS = 5000            


def _dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def fingers_extended(lm):
    """Índice, medio, anular y meñique: True si el dedo está extendido
    (la punta está más lejos de la muñeca que la articulación media)."""
    wrist = lm[WRIST]
    return [
        _dist(lm[tip], wrist) > _dist(lm[pip], wrist) * 1.15
        for tip, pip in zip(FINGER_TIPS, FINGER_PIPS)
    ]


def thumb_across_palm(lm):
    """True si la punta del pulgar está sobre la palma (cerca de su centro)."""
    palm, wrist = lm[PALM_CENTER], lm[WRIST]
    hand_size = _dist(wrist, palm) + 1e-6
    return _dist(lm[THUMB_TIP], palm) < hand_size * 0.7


def classify_hand_gesture(lm):
    """Devuelve 'open_thumb_in', 'fist_over_thumb' o None."""
    n_extended = sum(fingers_extended(lm))
    thumb_in = thumb_across_palm(lm)
    if n_extended >= 3 and thumb_in:
        return "open_thumb_in"
    if n_extended == 0 and thumb_in:
        return "fist_over_thumb"
    return None


class GestureTracker:
    """Recuerda, por sesión, si la usuaria ya hizo el paso 1 del gesto."""

    def __init__(self, window=SIGNAL_WINDOW_SEC, cooldown=SIGNAL_COOLDOWN_SEC,
                 ttl=SESSION_TTL_SEC, max_sessions=MAX_SESSIONS, clock=time.time):
        self.window, self.cooldown, self.ttl = window, cooldown, ttl
        self.max_sessions, self._clock = max_sessions, clock
        self._sessions = {}
        self._last_purge = clock()

    def __len__(self):
        return len(self._sessions)

    def update(self, key, gesture):
        """Registra el gesto visto en este fotograma. Devuelve True SOLO cuando se completa
        la señal (paso 1 y luego paso 2 dentro de la ventana, fuera del enfriamiento)."""
        now = self._clock()
        self._purge(now)
        st = self._sessions.get(key)
        if st is None:
            st = {"step1": None, "last_trigger": float("-inf"), "seen": now}
            self._sessions[key] = st
        st["seen"] = now

        detected = False
        if gesture == "open_thumb_in":
            st["step1"] = now
        elif gesture == "fist_over_thumb":
            if st["step1"] is not None and (now - st["step1"]) <= self.window:
                if (now - st["last_trigger"]) > self.cooldown:
                    detected = True
                    st["last_trigger"] = now
                st["step1"] = None         
        return detected

    def _purge(self, now):
        if now - self._last_purge < 30 and len(self._sessions) <= self.max_sessions:
            return
        self._last_purge = now
        self._sessions = {k: v for k, v in self._sessions.items() if now - v["seen"] <= self.ttl}
        if len(self._sessions) > self.max_sessions:
            keep = sorted(self._sessions.items(), key=lambda kv: kv[1]["seen"], reverse=True)[: self.max_sessions]
            self._sessions = dict(keep)
