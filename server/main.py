import os
import sys
from typing import Optional

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Add parent directory to sys.path
parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if parent_dir not in sys.path:
    sys.path.append(parent_dir)

from config.database import db
from controllers.auth import auth_router
from controllers.bailout import bailout_router
from controllers.webrtc import webrtc_router
from scripts.chatbot.chatbot import get_response

app = FastAPI(title="LexBail API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "headers"],
)

UPLOAD_FOLDER = "temp_uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.include_router(auth_router)
app.include_router(bailout_router)
app.include_router(webrtc_router)


class TestChatbotRequest(BaseModel):
    question: Optional[str] = None


@app.get("/")
async def home():
    return "MongoDB Connected!" if db is not None else "Connection Failed"


@app.post("/api/test-chatbot")
async def chat_bot(payload: TestChatbotRequest):
    output = get_response(payload.question)
    return {"success": True, "response": output}


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=5001, reload=True)
