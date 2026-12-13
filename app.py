
import os
import ast
import operator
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

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

def calculate(node):
    if isinstance(node, ast.Expression):
        return calculate(node.body)

    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value

    if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
        left = calculate(node.left)
        right = calculate(node.right)

        if isinstance(node.op, ast.Pow) and abs(right) > 10:
            raise ValueError("Daraja juda katta")

        result = OPERATORS[type(node.op)](left, right)

        if abs(result) > 10**15:
            raise ValueError("Natija juda katta")

        return result

    if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
        return OPERATORS[type(node.op)](calculate(node.operand))

    raise ValueError("Noto'g'ri matematik ifoda")

def calculator(message):
    try:
        expression = (
            message.strip()
            .replace("×", "*")
            .replace("✖", "*")
            .replace("÷", "/")
            .replace("−", "-")
            .replace("–", "-")
            .replace(" ", "")
            .replace(",", ".")
        )

        tree = ast.parse(expression, mode="eval")
        result = calculate(tree)

        if isinstance(result, float) and result.is_integer():
            result = int(result)

        return f"🧮 QEVORA kalkulyatori\n\nNatija: {result}"

    except ZeroDivisionError:
        return "Nolga bo'lish mumkin emas."
    except Exception:
        return None

async def translate_text(source, target, text):
    if len(text.encode("utf-8")) > 500:
        return "Matn juda uzun. Iltimos, qisqaroq matn yuboring."

    url = "https://api.mymemory.translated.net/get"

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                url,
                params={
                    "q": text,
                    "langpair": f"{source}|{target}"
                }
            )
            response.raise_for_status()
            data = response.json()

        if data.get("responseStatus") != 200:
            return "Tarjima xizmati hozir javob bermayapti."

        translated = data.get("responseData", {}).get("translatedText")

        if not translated:
            return "Tarjima topilmadi."

        return f"🌍 QEVORA TARJIMONI\n\n{translated}"

    except Exception:
        return "Tarjima xizmatiga ulanib bo'lmadi. Keyinroq urinib ko'ring."

async def send_message(chat_id, text):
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
    result = calculator(data.message)
    return {
        "reply": result or "QEVORA xabaringizni qabul qildi."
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
    text = message.get("text", "").strip()

    if not chat_id or not text:
        return {"ok": True}

    if text == "/start":
        reply = (
            "Assalomu alaykum! QEVORA'ga xush kelibsiz! ✨\n\n"
            "🧮 Hisoblash: 125 × 8\n"
            "🌍 Tarjima: /tr uz en Salom\n\n"
            "Til kodlari: uz, en, ru, tr"
        )

    elif text == "/help":
        reply = (
            "QEVORA YORDAM\n\n"
            "🧮 Misol: 125 × 8\n"
            "🌍 Tarjima: /tr uz en Salom\n\n"
            "uz — O'zbek\n"
            "en — Ingliz\n"
            "ru — Rus\n"
            "tr — Turk"
        )

    elif text.startswith(("/tr ", "/translate ")):
        parts = text.split(maxsplit=3)

        if len(parts) < 4:
            reply = (
                "Tarjima shakli:\n"
                "/tr uz en Salom dunyo\n\n"
                "Birinchi til — matn tili.\n"
                "Ikkinchi til — tarjima tili."
            )
        else:
            source = parts[1].lower()
            target = parts[2].lower()
            translation_text = parts[3]

            allowed = {"uz", "en", "ru", "tr"}

            if source not in allowed or target not in allowed:
                reply = "Til kodlari: uz, en, ru, tr"
            elif source == target:
                reply = "Tarjima uchun ikki xil til tanlang."
            else:
                reply = await translate_text(
                    source, target, translation_text
                )

    else:
        reply = calculator(text)

        if reply is None:
            reply = (
                "QEVORA xabaringizni oldi! ✨\n\n"
                "🧮 Hisoblash: 125 × 8\n"
                "🌍 Tarjima: /tr uz en Salom"
            )

    await send_message(chat_id, reply)
    return {"ok": True}
