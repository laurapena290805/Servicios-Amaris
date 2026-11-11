import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import newsService

ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]

app = FastAPI(title="Amaris · Noticias")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "service": "news"}


@app.get("/news/positive")
def positive_news():
    return newsService.get_positive_news()
