# Alpine, because the Bot API binary below is built for Alpine
FROM python:3.11-alpine

RUN apk add --no-cache ffmpeg libstdc++ openssl zlib
RUN mkdir -p /var/lib/telegram-bot-api
COPY --from=aiogram/telegram-bot-api:latest /usr/local/bin/telegram-bot-api /usr/local/bin/telegram-bot-api

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV PYTHONUNBUFFERED=1
CMD ["python", "-u", "start.py"]
