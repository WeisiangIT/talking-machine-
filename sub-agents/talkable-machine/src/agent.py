import os
import logging
from typing import Optional

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
import aiohttp

logger = logging.getLogger("hermes-sub-agent")
logging.basicConfig(level=logging.INFO)

LLM_URL = os.getenv("HERMES_LLM_URL")
LLM_MODEL = os.getenv("HERMES_LLM_MODEL")
LLM_API_KEY = os.getenv("HERMES_LLM_API_KEY")
AGENT_MODE = os.getenv("HERMES_AGENT_MODE", "default")
PORT = int(os.getenv("PORT", "8081"))

app = FastAPI(title=f"Hermes Sub-Agent: {AGENT_MODE}")

class ProcessRequest(BaseModel):
    text: str
    session_id: str
    context: Optional[list] = []
    source_language: Optional[str] = None
    target_language: Optional[str] = None
    detected_input_language: Optional[str] = None

class ProcessResponse(BaseModel):
    response: str
    audio_url: Optional[str] = None
    mode: str

async def call_llm(user_message: str, context: list, input_language: str) -> str:
    # Language-specific instructions
    lang_instructions = {
        "english": "You MUST respond in ENGLISH only.",
        "chinese": "你必须只用中文回复。",
        "malay": "Anda MESTI menjawab dalam BAHASA MELAYU sahaja."
    }
    
    # Dynamic system prompt based on detected input language
    system_prompt = f"""You are a friendly conversational AI.
CRITICAL RULE: Detect the language of the user's input and respond in the EXACT SAME LANGUAGE.
{lang_instructions.get(input_language, 'Respond in the same language as the user.')}
You can ONLY use English, Chinese, or Malay.
If user speaks English, reply in English.
If user speaks Chinese, reply in Chinese.
If user speaks Malay, reply in Malay.
NEVER mix languages. NEVER respond in a different language than the input.
Engage in natural, open-ended dialogue."""
    
    messages = [{"role": "system", "content": system_prompt}]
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

@app.post("/process", response_model=ProcessResponse)
async def process(request: ProcessRequest):
    logger.info(f"[{AGENT_MODE}] Processing: {request.text[:50]}...")
    logger.info(f"Input language: {request.detected_input_language}")
    
    response_text = await call_llm(
        request.text, 
        request.context,
        request.detected_input_language or "english"
    )
    
    return ProcessResponse(
        response=response_text,
        audio_url=None,
        mode=AGENT_MODE
    )

@app.get("/health")
async def health():
    return {"status": "healthy", "agent": AGENT_MODE}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
