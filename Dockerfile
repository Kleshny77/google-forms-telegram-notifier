FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    GOOGLE_CLIENT_SECRETS_PATH=/app/data/client_secret.json \
    GOOGLE_TOKEN_PATH=/app/data/token.json \
    DATABASE_PATH=/app/data/bot_data.db

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot/ bot/
COPY run.py .

RUN mkdir -p /app/data

CMD ["python", "run.py"]
