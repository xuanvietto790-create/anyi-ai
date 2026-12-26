FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ANYI_DATA_DIR=/var/lib/anyi-ai \
    ANYI_TEMP_DIR=/tmp/anyi-ai \
    ANYI_MODEL_DIR=/opt/models \
    ANYI_VOSK_MODEL=/opt/models/vosk-model-small-cn-0.22 \
    DEEPSEEK_TOKENIZER_PATH=/opt/models/deepseek-v4-tokenizer.json

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libgomp1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-lock.txt ./
RUN sed -E '/^(comtypes|pypiwin32|pywin32)==/d' requirements-lock.txt > requirements-linux.txt \
    && pip install --no-cache-dir -r requirements-linux.txt \
    && rm requirements-lock.txt requirements-linux.txt

COPY *.py ./
COPY static/ ./static/
RUN mkdir -p /var/lib/anyi-ai /tmp/anyi-ai /opt/models \
    && python -B setup_assets.py

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
