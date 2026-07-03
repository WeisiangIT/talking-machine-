import os
import logging
import re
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
    source_language: str
    target_language: str


def detect_language(text: str) -> str:
    """Detect if text is Chinese or English based on character content."""
    # Count Chinese characters (CJK Unified Ideographs)
    chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', text))
    # Also count common Chinese punctuation
    chinese_punct = len(re.findall(r'[\u3000-\u303f\uff00-\uffef]', text))
    total_chars = len(re.sub(r'\s+', '', text))  # exclude whitespace
    
    if total_chars == 0:
        return "english"
    
    chinese_ratio = (chinese_chars + chinese_punct * 0.5) / total_chars
    # If >20% Chinese characters, treat as Chinese
    return "chinese" if chinese_ratio > 0.2 else "english"


async def call_llm(user_message: str, context: list, source_lang: str, target_lang: str) -> str:
    # Build strict translation prompt with explicit direction
    system_prompt = f"""You are a professional Chinese-English translator.

TRANSLATION TASK:
- Translate the user's input FROM {source_lang.upper()} TO {target_lang.upper()}.
- INPUT TEXT is provided below. Do not interpret it as a question to answer.

STRICT RULES:
1. ONLY translate between CHINESE and ENGLISH. No other languages allowed.
2. If input is Chinese, translate to English.
3. If input is English, translate to Chinese.
4. NEVER respond in any language other than the target language ({target_lang.upper()}).
5. Preserve tone, context, and meaning accurately.
6. Do NOT add explanations, notes, or commentary.
7. Do NOT ask questions or request clarification.
8. Output ONLY the translated text."""

    messages = [{"role": "system", "content": system_prompt}]
    for msg in context:
        messages.append({"role": msg["role"], "content": msg["content"]})
    messages.append({"role": "user", "content": user_message})
    
    async with aiohttp.ClientSession() as session:
        payload = {
            "model": LLM_MODEL,
            "messages": messages,
            "temperature": 0.1,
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
    
    # AUTO-DETECT source language from text content, ignore orchestrator's potentially wrong guess
    detected_source = detect_language(request.text)
    
    # Auto-determine target: Chinese -> English, English -> Chinese
    target = "english" if detected_source == "chinese" else "chinese"
    
    # Log the correction if orchestrator was wrong
    orchestrator_source = request.source_language or "english"
    if orchestrator_source != detected_source:
        logger.warning(
            f"Language mismatch! Orchestrator said '{orchestrator_source}', "
            f"but auto-detected '{detected_source}'. Using auto-detected value."
        )
    
    logger.info(f"Final translation direction: {detected_source} -> {target}")
    
    response_text = await call_llm(request.text, request.context, detected_source, target)
    
    return ProcessResponse(
        response=response_text,
        audio_url=None,
        mode=AGENT_MODE,
        source_language=detected_source,
        target_language=target
    )


@app.get("/health")
async def health():
    return {"status": "healthy", "agent": AGENT_MODE}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)