
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="QEVORA API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://qevora-ai.github.io"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    message: str

@app.get("/")
def home():
    return {"status": "QEVORA server ishlayapti"}

@app.post("/chat")
def chat(data: ChatRequest):
    return {
        "reply": "QEVORA serveri tayyor. AI xizmati hali ulanmoqda."
    }
