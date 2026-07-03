FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    git curl ffmpeg \
    libportaudio2 libopus0 espeak-ng \
    nodejs npm ripgrep \
    pkg-config \
    libavformat-dev libavcodec-dev libavdevice-dev \
    libavutil-dev libswscale-dev libswresample-dev libavfilter-dev \
    libffi-dev libssl-dev python3-dev gcc g++ \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN mkdir -p /app/data /app/logs /app/skills

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY src/ ./src/
COPY config/ ./config/

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

CMD ["uvicorn", "src.orchestrator:app", "--host", "0.0.0.0", "--port", "8080"]