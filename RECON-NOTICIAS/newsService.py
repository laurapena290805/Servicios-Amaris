import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

FEED_URL = "https://news.google.com/rss/search"
FEED_PARAMS = "hl=es-419&gl=CO&ceid=CO:es-419"
QUERY = ('(mujer OR mujeres) (logro OR premio OR reconocimiento OR emprendedora OR '
         'líder OR científica OR campeona OR innovación) when:14d')

CACHE_TTL_S = 30 * 60
MAX_ITEMS = 8
MAX_BYTES = 2_000_000
REQUEST_TIMEOUT_S = 8

NEGATIVE = [
    "violenc", "feminicid", "asesin", "muert", "muer", "mato", "mata", "matan",
    "homicid", "agresi", "agred", "abus", "violacion", "violad", "acoso", "maltrat",
    "victima", "ataque", "atacar", "secuestr", "desaparec", "tragedi", "cadaver",
    "capturad", "captura", "detenid", "carcel", "condena", "golpe", "golpiz",
    "apunal", "balacera", "disparo", "baleada", "baleado", "herid", "luto",
    "falleci", "accident", "denuncia", "crimen", "delito", "trata", "explotacion",
    "suicid", "amenaz", "extors", "robo", "atraco", "masacre", "guerra", "bomba",
    "polemica", "escandalo", "critica", "pelea", "demanda",
]

POSITIVE = [
    "logro", "premio", "premia", "gana", "gano", "ganadora", "campeona", "reconoc",
    "lidera", "liderazgo", "exito", "emprend", "innov", "cientific", "inaugur",
    "record", "historic", "beca", "nombrada", "elegida", "orgullo", "destaca",
    "triunf", "medalla", "graduad", "lanza", "impulsa", "inspira", "pionera",
    "galardon", "homenaje", "celebra", "descubr", "primera mujer", "empoder",
]

_cache = {"at": 0.0, "data": None}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def is_positive_headline(title: str) -> bool:
    t = _norm(title)
    if any(w in t for w in NEGATIVE):
        return False
    return any(w in t for w in POSITIVE)


def _clean_title(title: str, source: str) -> str:
    title = re.sub(r"\s+", " ", title).strip()
    if source and title.endswith(" - " + source):
        title = title[: -len(source) - 3].rstrip()
    return title


def _fetch_feed() -> bytes:
    url = f"{FEED_URL}?q={quote_plus(QUERY)}&{FEED_PARAMS}"
    res = requests.get(url, timeout=REQUEST_TIMEOUT_S,
                       headers={"User-Agent": "Mozilla/5.0 (compatible; AmarisBot/1.0)"})
    res.raise_for_status()
    if len(res.content) > MAX_BYTES:
        raise ValueError("Respuesta demasiado grande")
    return res.content


def parse_feed(xml_bytes: bytes) -> list:
    root = ET.fromstring(xml_bytes)
    items, seen = [], set()
    for it in root.iter("item"):
        raw_title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None else ""
        if not raw_title or not link.startswith("https://"):
            continue
        title = _clean_title(raw_title, source)
        key = _norm(title)
        if key in seen or not is_positive_headline(title):
            continue
        seen.add(key)
        try:
            published = parsedate_to_datetime(it.findtext("pubDate") or "")
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            published = datetime.fromtimestamp(0, tz=timezone.utc)
        items.append({"title": title, "source": source, "link": link,
                      "published": published.isoformat(), "_ts": published.timestamp()})
    items.sort(key=lambda x: x["_ts"], reverse=True)
    for x in items:
        x.pop("_ts")
    return items[:MAX_ITEMS]


def get_positive_news() -> dict:
    """Devuelve {items, updatedAt, stale}. Nunca lanza: ante un fallo usa la caché vieja."""
    now = time.time()
    if _cache["data"] is not None and now - _cache["at"] < CACHE_TTL_S:
        return {**_cache["data"], "stale": False}
    try:
        items = parse_feed(_fetch_feed())
        data = {"items": items, "updatedAt": datetime.now(timezone.utc).isoformat()}
        _cache.update(at=now, data=data)
        return {**data, "stale": False}
    except Exception:
        if _cache["data"] is not None:
            return {**_cache["data"], "stale": True}
        return {"items": [], "updatedAt": None, "stale": True, "error": "unavailable"}