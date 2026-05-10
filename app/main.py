from dotenv import load_dotenv
load_dotenv()

import logging
import os
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ingest RAG documents on startup so the first query isn't slow
    try:
        from app.rag.pipeline import ingest
        from app.database import init_db
        init_db()
        count = ingest()
        logger.info(f"Startup complete — RAG: {count} chunks ready.")
    except Exception as e:
        logger.warning(f"Startup ingest warning (non-fatal): {e}")
    yield


app = FastAPI(title="Finance Chatbot", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# serve the frontend from /ui
UI_DIR = os.path.join(os.path.dirname(__file__), "..", "ui")
if os.path.exists(UI_DIR):
    app.mount("/ui", StaticFiles(directory=UI_DIR, html=True), name="ui")


# ── models ───────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str


# ── routes ───────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs", "ui": "/ui"}


@app.get("/health")
def health():
    rag_ok = False
    try:
        import chromadb
        from app.rag.pipeline import CHROMA_DIR, COLLECTION_NAME, _embedding_fn
        client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        col    = client.get_collection(COLLECTION_NAME, embedding_function=_embedding_fn())
        rag_ok = col.count() > 0
    except Exception:
        pass

    llm_ok = bool(os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY"))

    return {
        "rag":  "ready" if rag_ok  else "not_ingested",
        "llm":  "configured" if llm_ok else "missing_api_key",
        "bank": os.getenv("BANK_API_URL", "http://localhost:8001"),
    }


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    msg = req.message.strip()
    if not msg:
        raise HTTPException(400, "message cannot be empty")

    session_id = req.session_id or str(uuid.uuid4())

    from app.agent.chatbot import chat as agent_chat
    reply = agent_chat(msg, session_id=session_id)

    return ChatResponse(reply=reply, session_id=session_id)


@app.delete("/session/{session_id}")
def delete_session(session_id: str):
    from app.agent.chatbot import clear_session
    clear_session(session_id)
    return {"cleared": session_id}


@app.post("/rag/reingest")
def reingest():
    from app.rag.pipeline import ingest
    count = ingest(force=True)
    return {"chunks_indexed": count}
