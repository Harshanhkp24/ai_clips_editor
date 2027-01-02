FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY services/api/requirements.txt ./services/api/requirements.txt
RUN pip install --no-cache-dir -r services/api/requirements.txt

COPY services ./services
ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    CLIPS_AI_DATA_DIR=/var/lib/clips-ai \
    OUTPUT_DIR=/var/lib/clips-ai/exports \
    WHISPER_CACHE_DIR=/var/cache/clips-ai/faster-whisper

EXPOSE 8134
CMD ["python", "-m", "uvicorn", "services.api.app.main:app", "--host", "0.0.0.0", "--port", "8134"]
