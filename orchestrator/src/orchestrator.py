import os
import logging
import sqlite3
import uuid
import re
import string
import tempfile
from typing import Optional, Dict, Any, List
from contextlib import contextmanager
import asyncio
import json


import uvicorn
from fastapi import FastAPI, UploadFile, File, Form, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import aiohttp

from funasr import AutoModel
from funasr.utils.postprocess_utils import rich_transcription_postprocess

# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════
logger = logging.getLogger("hermes-orchestrator")
logging.basicConfig(level=logging.INFO)

DEFAULT_MODE = "talkable_machine"

LLM_URL = os.getenv("HERMES_LLM_URL", "http://host.docker.internal:2500/v1")
LLM_API_KEY = os.getenv("HERMES_LLM_API_KEY", "lm-studio")
DB_PATH = os.getenv("HERMES_DB_PATH", "/app/data/memory.db")
TTS_URL = os.getenv("HERMES_TTS_URL", "http://host.docker.internal:8086/tts")
AUDIO_OUTPUT_DIR = os.getenv("HERMES_AUDIO_DIR", "/app/shared/audio_output")

# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS (defined BEFORE they are used)
# ═══════════════════════════════════════════════════════════════════════════════
def _strip_punctuation(text: str) -> str:
    """Remove all punctuation and lowercase for flexible keyword matching."""
    return text.lower().translate(str.maketrans('', '', string.punctuation)).strip()

# ═══════════════════════════════════════════════════════════════════════════════
# STICKY MODE STATE
# ═══════════════════════════════════════════════════════════════════════════════
_current_mode = DEFAULT_MODE

MODE_KEYWORDS = {
    "talkable_machine": ["change to normal chat mode"],
    "professor_summarizer": ["change to professor mode"],
    "translator": ["change to translate mode"],
    "meeting_scribe": ["change to meeting scribe mode", "change to meeting mode"],
    "recipe_coach": ["change to recipe coach mode"],
}

# Pre-compute clean keywords once at startup (NOW _strip_punctuation exists!)
_CLEAN_KEYWORDS: Dict[str, List[str]] = {
    mode: [_strip_punctuation(kw) for kw in keywords]
    for mode, keywords in MODE_KEYWORDS.items()
}

AGENT_URLS = {
    "talkable_machine": "http://sub-talkable-machine:8082/process",
    "professor_summarizer": "http://sub-professor:8083/process",
    "translator": "http://sub-translator:8081/process",
    "meeting_scribe": "http://sub-meeting-scribe:8084/process",
    "recipe_coach": "http://sub-recipe-coach:8085/process",
}

# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════
def _strip_punctuation(text: str) -> str:
    """Remove all punctuation and lowercase for flexible keyword matching."""
    return text.lower().translate(str.maketrans('', '', string.punctuation)).strip()

@contextmanager
def db_transaction():
    """Context manager for SQLite transactions. Yields cursor, auto-commits/closes."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        yield cursor
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"DB transaction failed: {e}")
        raise
    finally:
        conn.close()

# ═══════════════════════════════════════════════════════════════════════════════
# PYDANTIC MODELS
# ═══════════════════════════════════════════════════════════════════════════════
class AudioUploadResponse(BaseModel):
    session_id: str
    mode: str
    transcription: str
    response: str
    audio_url: Optional[str] = None
    source_language: Optional[str] = None
    target_language: Optional[str] = None

class HealthResponse(BaseModel):
    status: str
    service: str
    stt_backend: str

# ═══════════════════════════════════════════════════════════════════════════════
# DATABASE
# ═══════════════════════════════════════════════════════════════════════════════
def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with db_transaction() as cursor:
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                role TEXT,
                content TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            )
        ''')

def save_session(session_id: str, mode: str) -> None:
    with db_transaction() as cursor:
        cursor.execute(
            "INSERT OR REPLACE INTO sessions (session_id, mode) VALUES (?, ?)",
            (session_id, mode)
        )

def save_message(session_id: str, role: str, content: str) -> None:
    with db_transaction() as cursor:
        cursor.execute(
            "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
            (session_id, role, content)
        )

def get_context(session_id: str) -> List[Dict[str, str]]:
    try:
        with db_transaction() as cursor:
            cursor.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY created_at DESC LIMIT 10",
                (session_id,)
            )
            rows = cursor.fetchall()
            return [{"role": r[0], "content": r[1]} for r in reversed(rows)]
    except Exception as e:
        logger.error(f"Failed to get context: {e}")
        return []

# ═══════════════════════════════════════════════════════════════════════════════
# LANGUAGE & MODE DETECTION
# ═══════════════════════════════════════════════════════════════════════════════
def detect_language(text: str) -> str:
    chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', text))
    chinese_punct = len(re.findall(r'[\u3000-\u303f\uff00-\uffef]', text))
    total_chars = len(re.sub(r'\s+', '', text))
    if total_chars == 0:
        return "english"
    ratio = (chinese_chars + chinese_punct * 0.5) / total_chars
    return "chinese" if ratio > 0.2 else "english"

def detect_mode(text: str, session_id: str) -> str:
    global _current_mode
    
    text_clean = _strip_punctuation(text)
    logger.info(f"Cleaned text for matching: '{text_clean}'")
    
    for mode, keywords in _CLEAN_KEYWORDS.items():
        if any(kw in text_clean for kw in keywords):
            _current_mode = mode
            logger.info(f"🔁 KEYWORD DETECTED: Mode switched to '{mode}'")
            return mode
    
    logger.info(f"🔄 NO KEYWORD: Staying in sticky mode '{_current_mode}'")
    return _current_mode

# ═══════════════════════════════════════════════════════════════════════════════
# SENSEVOICE STT
# ═══════════════════════════════════════════════════════════════════════════════
class STTProcessor:
    def __init__(self):
        self.model = None
        self.load_model()
    
    def load_model(self):
        model_dir = os.getenv("SENSEVOICE_MODEL", "iic/SenseVoiceSmall")
        device = os.getenv("SENSEVOICE_DEVICE", "cpu")
        
        self.model = AutoModel(
            model=model_dir,
            trust_remote_code=True,
            vad_model="fsmn-vad",
            vad_kwargs={"max_single_segment_time": 30000},
            device=device,
        )
        logger.info(f"Loaded SenseVoice-Small on {device}")
    
    def transcribe(self, audio_path: str) -> Dict[str, Any]:
        res = self.model.generate(
            input=audio_path,
            cache={},
            language="auto",
            use_itn=True,
            batch_size_s=60,
            merge_vad=True,
            merge_length_s=15,
        )
        
        text = rich_transcription_postprocess(res[0]["text"])
        language = res[0].get("language", "auto")
        if not language or language == "auto":
            language = detect_language(text)
        
        return {
            "text": text,
            "language": language,
            "probability": 1.0
        }

stt_processor = STTProcessor()

# ═══════════════════════════════════════════════════════════════════════════════
# LLM / AGENT / TTS
# ═══════════════════════════════════════════════════════════════════════════════
async def call_sub_agent(
    mode: str,
    text: str,
    session_id: str,
    context: List[Dict[str, str]],
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None
) -> Dict[str, Any]:
    url = AGENT_URLS.get(mode, AGENT_URLS[DEFAULT_MODE])
    
    payload = {
        "text": text,
        "session_id": session_id,
        "context": context,
        "source_language": source_lang,
        "target_language": target_lang,
        "detected_input_language": source_lang
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, timeout=60) as resp:
            return await resp.json()

async def generate_tts(text: str, mode: str) -> Optional[str]:
    try:
        async with aiohttp.ClientSession() as session:
            detected = detect_language(text)
            voice = "zh-CN-XiaoxiaoNeural" if detected == "chinese" else "en-US-AriaNeural"

            async with session.post(TTS_URL, json={"text": text, "voice": voice}) as resp:
                if resp.status == 200:
                    result = await resp.json()
                    return result.get("audio_url")
    except Exception as e:
        logger.error(f"TTS failed: {e}")

    return None

# ═══════════════════════════════════════════════════════════════════════════════
# FASTAPI APPLICATION
# ═══════════════════════════════════════════════════════════════════════════════
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    os.makedirs(AUDIO_OUTPUT_DIR, exist_ok=True)
    logger.info("Hermes Orchestrator started")
    yield
    logger.info("Hermes Orchestrator shutting down")

app = FastAPI(title="Hermes Orchestrator", lifespan=lifespan)

app.mount("/audio", StaticFiles(directory=AUDIO_OUTPUT_DIR), name="audio")

app.mount(
    "/test",
    StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True),
    name="test"
)

@app.post("/upload", response_model=AudioUploadResponse)
async def upload_audio(
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None)
):
    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        stt = stt_processor.transcribe(tmp_path)
        text = stt["text"].strip()
        detected_lang = detect_language(text)

        if not session_id:
            session_id = str(uuid.uuid4())

        mode = detect_mode(text, session_id)

        source_lang = None
        target_lang = None
        if mode == "translator":
            source_lang = detected_lang
            target_lang = "english" if source_lang == "chinese" else "chinese"

        save_session(session_id, mode)
        save_message(session_id, "user", text)

        context = get_context(session_id)
        result = await call_sub_agent(mode, text, session_id, context, source_lang, target_lang)

        response_text = result.get("response", "")
        save_message(session_id, "assistant", response_text)

        audio_url = await generate_tts(response_text, mode)

        return AudioUploadResponse(
            session_id=session_id,
            mode=mode,
            transcription=text,
            response=response_text,
            audio_url=audio_url,
            source_language=source_lang,
            target_language=target_lang
        )
    finally:
        os.unlink(tmp_path)


class VoiceResult(BaseModel):
    session_id: str
    mode: str
    transcription: str
    response: str
    audio_url: Optional[str] = None
    source_language: Optional[str] = None
    target_language: Optional[str] = None

async def convert_audio_to_wav(input_path: str, output_path: str) -> None:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y",
        "-i", input_path,
        "-ac", "1",
        "-ar", "16000",
        output_path,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()

    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg conversion failed: {stderr.decode(errors='ignore')}")


async def process_audio_file(audio_path: str, session_id: Optional[str] = None) -> VoiceResult:
    stt = stt_processor.transcribe(audio_path)
    text = stt["text"].strip()
    detected_lang = detect_language(text)

    if not session_id:
        session_id = str(uuid.uuid4())

    if not text:
        return VoiceResult(
            session_id=session_id,
            mode=_current_mode,
            transcription="",
            response="",
        )

    mode = detect_mode(text, session_id)

    source_lang = None
    target_lang = None
    if mode == "translator":
        source_lang = detected_lang
        target_lang = "english" if source_lang == "chinese" else "chinese"

    save_session(session_id, mode)
    save_message(session_id, "user", text)

    context = get_context(session_id)
    result = await call_sub_agent(mode, text, session_id, context, source_lang, target_lang)

    response_text = result.get("response", "")
    save_message(session_id, "assistant", response_text)

    audio_url = await generate_tts(response_text, mode)

    return VoiceResult(
        session_id=session_id,
        mode=mode,
        transcription=text,
        response=response_text,
        audio_url=audio_url,
        source_language=source_lang,
        target_language=target_lang,
    )


@app.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket):
    await websocket.accept()
    session_id: Optional[str] = None
    chunks: List[bytes] = []

    try:
        await websocket.send_json({
            "type": "ready",
            "wake_word": "hello daisey",
            "shutdown_word": "turnoff daisey",
            "idle_timeout_seconds": 60,
        })

        while True:
            message = await websocket.receive()

            if "bytes" in message and message["bytes"] is not None:
                chunks.append(message["bytes"])
                continue

            if "text" not in message or message["text"] is None:
                continue

            payload = json.loads(message["text"])
            message_type = payload.get("type")

            if message_type == "start":
                session_id = payload.get("session_id") or session_id or str(uuid.uuid4())
                chunks = []
                await websocket.send_json({"type": "started", "session_id": session_id})

            elif message_type == "cancel":
                chunks = []
                await websocket.send_json({"type": "cancelled", "session_id": session_id})

            elif message_type == "shutdown":
                chunks = []
                await websocket.send_json({"type": "shutdown", "session_id": session_id})

            elif message_type == "commit":
                if not chunks:
                    await websocket.send_json({"type": "empty", "session_id": session_id})
                    continue

                mime_type = payload.get("mime_type", "audio/webm")
                suffix = mime_type.split("/")[-1].split(";")[0]

                with tempfile.NamedTemporaryFile(delete=False, suffix=f".{suffix}") as source:
                    source.write(b"".join(chunks))
                    source_path = source.name

                wav_file = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
                wav_path = wav_file.name
                wav_file.close()

                chunks = []

                try:
                    await convert_audio_to_wav(source_path, wav_path)
                    result = await process_audio_file(wav_path, session_id)
                    session_id = result.session_id

                    await websocket.send_json({
                        "type": "result",
                        **result.model_dump(),
                    })

                except Exception as e:
                    logger.exception("Voice WebSocket processing failed")
                    await websocket.send_json({
                        "type": "error",
                        "message": str(e),
                    })

                finally:
                    for path in (source_path, wav_path):
                        try:
                            os.unlink(path)
                        except OSError:
                            pass

    except WebSocketDisconnect:
        logger.info("Voice WebSocket disconnected")

@app.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="healthy",
        service="orchestrator",
        stt_backend="sensevoice"
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)
