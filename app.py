
import os
import httpx

from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="QEVORA API")

BOT_TOKEN = os.getenv("BOT_TOKEN")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")
WEBHOOK_URL = "https://qevora-api.onrender.com/telegram/webhook"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://qevora-ai.github.io"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    message: str

async def send_message(chat_id: int, text: str):
    if not BOT_TOKEN:
        return

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    async with httpx.AsyncClient(timeout=20) as client:
        await client.post(
            url,
            json={"chat_id": chat_id, "text": text}
        )

@app.on_event("startup")
async def setup_webhook():
    if not BOT_TOKEN or not WEBHOOK_SECRET:
        print("Telegram sozlamalari to'liq emas")
        return

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook"

    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            url,
            json={
                "url": WEBHOOK_URL,
                "secret_token": WEBHOOK_SECRET
            }
        )
        print("Webhook:", response.json())

@app.get("/")
def home():
    return {"status": "QEVORA server ishlayapti"}

@app.post("/chat")
def chat(data: ChatRequest):
    return {
        "reply": "QEVORA xabaringizni qabul qildi. AI xizmati ulanmoqda."
    }

@app.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    secret: str = Header(
        default="",
        alias="X-Telegram-Bot-Api-Secret-Token"
    )
):
    if not WEBHOOK_SECRET or secret != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")

    update = await request.json()
    message = update.get("message", {})
    chat = message.get("chat", {})
    chat_id = chat.get("id")
    text = message.get("text", "")

    if not chat_id or not text:
        return {"ok": True}

    if text == "/start":
        reply = (
            "Assalomu alaykum! QEVORA'ga xush kelibsiz! ✨\n\n"
            "Men sizning kundalik AI yordamchingizman.\n"
            "Savolingizni yozing!"
        )
    elif text == "/help":
        reply = (
            "QEVORA yordam bo'limi\n\n"
            "/start — Bosh sahifa\n"
            "/help — Yordam\n\n"
            "Tez orada yangi xizmatlar qo'shiladi."
        )
    else:
        reply = (
            "Xabaringizni oldim! ✨\n"
            "Hozir QEVORA AI xizmati ulanmoqda."
        )

    await send_message(chat_id, reply)
    return {"ok": True}
