import os
import logging
from typing import Optional

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
import aiohttp
import edge_tts

logger = logging.getLogger("hermes-sub-agent")
logging.basicConfig(level=logging.INFO)

LLM_URL = os.getenv("HERMES_LLM_URL")
LLM_MODEL = os.getenv("HERMES_LLM_MODEL")
LLM_API_KEY = os.getenv("HERMES_LLM_API_KEY")
AGENT_MODE = os.getenv("HERMES_AGENT_MODE", "default")
SYSTEM_PROMPT = os.getenv("HERMES_SYSTEM_PROMPT", "You are a helpful assistant.")
PORT = int(os.getenv("PORT", "8081"))

app = FastAPI(title=f"Hermes Sub-Agent: {AGENT_MODE}")

class ProcessRequest(BaseModel):
    text: str
    session_id: str
    context: Optional[list] = []

class ProcessResponse(BaseModel):
    response: str
    audio_url: Optional[str] = None
    mode: str

async def call_llm(user_message: str, context: list) -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for msg in context:
        messages.append({"role": msg["role"], "content": msg["content"]})
    messages.append({"role": "user", "content": user_message})
    
    async with aiohttp.ClientSession() as session:
        payload = {
            "model": LLM_MODEL,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 2048
        }
        headers = {
            "Authorization": f"Bearer {LLM_API_KEY}",
            "Content-Type": "application/json"
        }
        async with session.post(
            f"{LLM_URL}/chat/completions",
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=60)
        ) as resp:
            result = await resp.json()
            return result["choices"][0]["message"]["content"]

async def generate_tts(text: str, session_id: str) -> str:
    output_file = f"/app/data/tts_{session_id}_{AGENT_MODE}.mp3"
    communicate = edge_tts.Communicate(text, "en-US-AriaNeural")
    await communicate.save(output_file)
    return output_file

@app.post("/process", response_model=ProcessResponse)
async def process(request: ProcessRequest):
    logger.info(f"[{AGENT_MODE}] Processing: {request.text[:50]}...")
    response_text = await call_llm(request.text, request.context)
    
    try:
        audio_path = await generate_tts(response_text, request.session_id)
        audio_url = f"/audio/{os.path.basename(audio_path)}"
    except Exception as e:
        logger.error(f"TTS error: {e}")
        audio_url = None
    
    return ProcessResponse(
        response=response_text,
        audio_url=audio_url,
        mode=AGENT_MODE
    )

@app.get("/health")
async def health():
    return {"status": "healthy", "agent": AGENT_MODE}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
