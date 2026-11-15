FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken

WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# tiktoken のエンコーディングをビルド時に取得しておく（実行時の外部ダウンロードを避ける）
RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

COPY app/ ./app/
COPY config/ ./config/
COPY tests/ ./tests/

RUN mkdir -p /app/data/db /app/data/uploads /app/data/reports

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
