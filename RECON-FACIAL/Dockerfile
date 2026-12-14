FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TF_CPP_MIN_LOG_LEVEL=2 \
    TF_ENABLE_ONEDNN_OPTS=0

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libportaudio2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY main.py gesture.py best_emotion_model.keras ./

RUN ls -l best_emotion_model.keras && sha256sum best_emotion_model.keras \
    && pip list 2>/dev/null | grep -i -E "^(h5py|keras|tensorflow|numpy|ml-dtypes) " \
    && python -c "import zipfile; z=zipfile.ZipFile('best_emotion_model.keras'); print(z.namelist()); print(z.read('metadata.json').decode())"

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 8002
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8002"]