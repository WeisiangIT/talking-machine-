import os
import asyncio
import edge_tts
from fastapi import FastAPI
from pydantic import BaseModel
from typing import Optional
import uvicorn

app = FastAPI(title="Hermes TTS Server")

OUTPUT_DIR = "C:/Users/wei siang/Documents/Saleseman bot/hermes-docker/shared/audio_output"
os.makedirs(OUTPUT_DIR, exist_ok=True)

class TTSRequest(BaseModel):
    text: str
    voice: Optional[str] = None

VOICE_MAP = {
    "chinese": "zh-CN-XiaoxiaoNeural",
    "english": "en-US-AriaNeural",
    "malay": "ms-MY-YasminNeural",
}

@app.post("/tts")
async def generate_tts(req: TTSRequest):
    if req.voice:
        voice = req.voice
    elif any('\u4e00' <= c <= '\u9fff' for c in req.text):
        voice = VOICE_MAP["chinese"]
    else:
        voice = VOICE_MAP["english"]
    
    filename = f"tts_{hash(req.text) & 0xFFFFFFFF}.mp3"
    filepath = os.path.join(OUTPUT_DIR, filename)
    
    if not os.path.exists(filepath):
        communicate = edge_tts.Communicate(req.text, voice)
        await communicate.save(filepath)
    
    # POINT TO ORCHESTRATOR (port 8081) which serves /audio
    return {
            "audio_url": f"http://localhost:8081/audio/{filename}",
        "filepath": filepath
    }

@app.get("/health")
async def health():
    return {"status": "healthy", "service": "tts"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8086)
