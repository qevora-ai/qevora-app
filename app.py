from datetime import datetime
from zoneinfo import ZoneInfo
import os
import ast
import operator
import sqlite3
import asyncio
import logging
import hashlib
import hmac
import json
import time
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl

import httpx
from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# ---------------- CONFIG ----------------

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_API_URL = os.getenv("AI_API_URL", "")
AI_MODEL = os.getenv("AI_MODEL", "")
WEBHOOK_URL = "https://qevora-api.onrender.com/telegram/webhook"

DB_PATH = os.getenv("DB_PATH", "qevora.db")
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("qevora")

# ---------------- DATABASE ----------------

def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            done INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )""")
        conn.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            body TEXT NOT NULL,
            created_at INTEGER NOT NULL
        )""")
        conn.execute("""
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            body TEXT NOT NULL,
            due_at INTEGER NOT NULL,
            sent INTEGER DEFAULT 0
        )""")

# ---------------- CALCULATOR ----------------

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
            message.strip().replace("×", "*").replace("✖", "*")
            .replace("÷", "/").replace("−", "-").replace("–", "-")
            .replace(" ", "").replace(",", ".")
        )
        result = calculate(ast.parse(expression, mode="eval"))
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return f"🧮 QEVORA kalkulyatori\n\nNatija: {result}"
    except ZeroDivisionError:
        return "Nolga bo'lish mumkin emas."
    except Exception:
        return None

# ---------------- TRANSLATOR ----------------


LANGUAGES = {"uz", "en", "ru", "tr"}

async def translate_text(source, target, text):
    if len(text.encode("utf-8")) > 500:
        return "Matn juda uzun. 500 baytdan qisqa matn yuboring."

    if source not in LANGUAGES or target not in LANGUAGES:
        return "Til kodi noto'g'ri."

    if source == target:
        return f"🌍 QEVORA TARJIMONI\n\n{text}"

    timeout = httpx.Timeout(8.0, connect=3.0)

    async with httpx.AsyncClient(timeout=timeout) as client:

        # 1. MyMemory
        try:
            response = await client.get(
                "https://api.mymemory.translated.net/get",
                params={
                    "q": text,
                    "langpair": f"{source}|{target}"
                }
            )
            response.raise_for_status()
            data = response.json()

            if data.get("responseStatus") == 200:
                result = data.get(
                    "responseData", {}
                ).get("translatedText")

                if result:
                    return f"🌍 QEVORA TARJIMONI\n\n{result}"

        except Exception:
            log.warning("MyMemory ishlamadi, zaxira tarjimonga o'tilmoqda.")

        # 2. Google zaxira tarjimoni
        try:
            response = await client.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source,
                    "tl": target,
                    "dt": "t",
                    "q": text
                }
            )
            response.raise_for_status()
            data = response.json()

            result = "".join(
                part[0] for part in data[0] if part[0]
            )

            if result:
                return f"🌍 QEVORA TARJIMONI\n\n{result}"

        except Exception:
            log.exception("Google tarjima xatosi")

    return "Tarjima xizmatlari hozir ishlamayapti. Keyinroq urinib ko'ring."


# ---------------- AI CHAT ----------------

import asyncio


async def ai_reply(message):
    if not AI_API_KEY:
        return "Gemini API kaliti sozlanmagan."

    model = AI_MODEL or "gemini-flash-latest"

    url = (
        f"https://generativelanguage.googleapis.com/"
        f"v1beta/models/{model}:generateContent"
    )

    timeout = httpx.Timeout(25.0, connect=5.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(2):
            try:
                response = await client.post(
                    url,
                    headers={
                        "x-goog-api-key": AI_API_KEY,
                        "Content-Type": "application/json"
                    },
                    json={
                        "contents": [{
                            "parts": [{"text": message}]
                        }],
                        "generationConfig": {
                            "maxOutputTokens": 512,
                            "temperature": 0.7
                        }
                    }
                )

                response.raise_for_status()
                data = response.json()

                candidates = data.get("candidates", [])

                if not candidates:
                    return "AI hozir javob bera olmadi."

                parts = candidates[0].get(
                    "content", {}
                ).get("parts", [])

                answer = "".join(
                    p.get("text", "") for p in parts
                ).strip()

                return answer or "AI javobi bo'sh qaytdi."

            except httpx.HTTPStatusError as e:
                status = e.response.status_code

                if status in (502, 503, 504, 429) and attempt == 0:
                    await asyncio.sleep(0.7)
                    continue

                log.error("Gemini HTTP xatosi: %s", status)
                return "AI xizmatida vaqtinchalik xatolik."

            except Exception:
                log.exception("Gemini AI xatosi")
                return "AI xizmatiga ulanishda xatolik."

    return "AI hozir javob bera olmadi."


# ---------------- TELEGRAM ----------------

async def send_message(chat_id, text):
    if not BOT_TOKEN:
        log.error("BOT_TOKEN sozlanmagan")
        return False

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                json={"chat_id": chat_id, "text": text}
            )

            response.raise_for_status()
            data = response.json()

            if not data.get("ok"):
                log.error("Telegram xatosi: %s", data)
                return False

            return True

    except Exception:
        log.exception("Telegram xabar yuborish xatosi")
        return False

# ---------------- REMINDER WORKER ---------------

async def reminder_worker():
    while True:
        try:
            now = int(time.time())

            with db() as conn:
                rows = conn.execute(
                    """SELECT * FROM reminders
                    WHERE sent=0 AND due_at<=?""",
                    (now,)
                ).fetchall()

            for row in rows:
                success = await send_message(
                    row["chat_id"],
                    "🔔 QEVORA ESLATMASI\n\n" + row["body"]
                )

                if success:
                    with db() as conn:
                        conn.execute(
                            "UPDATE reminders SET sent=1 WHERE id=?",
                            (row["id"],)
                        )
                    log.info("Eslatma yuborildi: %s", row["id"])
                else:
                    log.warning(
                        "Eslatma yuborilmadi, qayta uriniladi: %s",
                        row["id"]
                    )

        except Exception:
            log.exception("Eslatma tekshirish xatosi")

        await asyncio.sleep(20)
# ---------------- REQUEST MODELS ----------------

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)

class UserText(BaseModel):
    user_id: int
    text: str = Field(min_length=1, max_length=2000)

class ReminderRequest(BaseModel):
    user_id: int
    chat_id: int
    text: str = Field(min_length=1, max_length=1000)
    due_at: int

class TranslateRequest(BaseModel):
    source: str
    target: str
    text: str = Field(min_length=1, max_length=500)

# ---------------- API ----------------

@app.get("/")
def home():
    return {"status": "QEVORA 2.0 ishlayapti"}

@app.get("/health")
def health():
    return {"ok": True, "version": "2.0"}

@app.post("/chat")
async def chat(data: ChatRequest):
    result = calculator(data.message)
    if result:
        return {"reply": result}
    return {"reply": await ai_reply(data.message)}

@app.post("/translate")
async def translate_api(data: TranslateRequest):
    if data.source not in LANGUAGES or data.target not in LANGUAGES:
        raise HTTPException(400, "Til kodi noto'g'ri")
    if data.source == data.target:
        raise HTTPException(400, "Ikki xil til tanlang")
    return {
        "reply": await translate_text(
            data.source, data.target, data.text
        )
    }

@app.post("/tasks")
def add_task(data: UserText):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO tasks(user_id,title,created_at) VALUES(?,?,?)",
            (data.user_id, data.text, int(time.time()))
        )
        return {"ok": True, "id": cur.lastrowid}

@app.get("/tasks/{user_id}")
def get_tasks(user_id: int):
    with db() as conn:
        rows = conn.execute(
            "SELECT id,title,done FROM tasks WHERE user_id=? ORDER BY id DESC",
            (user_id,)
        ).fetchall()
    return {"tasks": [dict(row) for row in rows]}

@app.post("/tasks/{task_id}/done")
def finish_task(task_id: int, user_id: int):
    with db() as conn:
        cur = conn.execute(
            "UPDATE tasks SET done=1 WHERE id=? AND user_id=?",
            (task_id, user_id)
        )
    if cur.rowcount == 0:
        raise HTTPException(404, "Reja topilmadi")
    return {"ok": True}

@app.post("/notes")
def add_note(data: UserText):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO notes(user_id,body,created_at) VALUES(?,?,?)",
            (data.user_id, data.text, int(time.time()))
        )
        return {"ok": True, "id": cur.lastrowid}

@app.get("/notes/{user_id}")
def get_notes(user_id: int):
    with db() as conn:
        rows = conn.execute(
            "SELECT id,body,created_at FROM notes WHERE user_id=? ORDER BY id DESC",
            (user_id,)
        ).fetchall()
    return {"notes": [dict(row) for row in rows]}

@app.delete("/notes/{note_id}")
def delete_note(note_id: int, user_id: int):
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM notes WHERE id=? AND user_id=?",
            (note_id, user_id)
        )
    if cur.rowcount == 0:
        raise HTTPException(404, "Yozuv topilmadi")
    return {"ok": True}

@app.post("/reminders")
def add_reminder(data: ReminderRequest):
    if data.due_at <= int(time.time()):
        raise HTTPException(400, "Eslatma vaqti kelajakda bo'lishi kerak")
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO reminders
            (user_id,chat_id,body,due_at) VALUES(?,?,?,?)""",
            (data.user_id, data.chat_id, data.text, data.due_at)
        )
    return {"ok": True, "id": cur.lastrowid}

@app.get("/reminders/{user_id}")
def get_reminders(user_id: int):
    with db() as conn:
        rows = conn.execute(
            """SELECT id,body,due_at,sent FROM reminders
            WHERE user_id=? ORDER BY due_at""", (user_id,)
        ).fetchall()
    return {"reminders": [dict(row) for row in rows]}

# ---------------- TELEGRAM COMMANDS ----------------

HELP_TEXT = (
    "✨ QEVORA 2.0\n\n"
    "🧮 Hisoblash: 125 × 8\n"
    "🌍 Tarjima: /tr uz en Salom\n"
    "💬 AI: /ai Savolingiz\n"
    "📅 Reja qo'shish: /task Dars qilish\n"
    "📋 Rejalar: /tasks\n"
    "📝 Yozuv: /note Bugungi fikrim\n"
    "📖 Yozuvlar: /notes\n"
    "🔔 Eslatma: /remind 2026-12-20 18:30 Dars qilish\n\n"
    "Til kodlari: uz, en, ru, tr"
)

@app.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    secret: str = Header(
        default="",
        alias="X-Telegram-Bot-Api-Secret-Token"
    )
):
    if not WEBHOOK_SECRET or not hmac.compare_digest(secret, WEBHOOK_SECRET):
        raise HTTPException(403, "Forbidden")

    update = await request.json()
    message = update.get("message", {})
    chat = message.get("chat", {})
    chat_id = chat.get("id")
    user_id = message.get("from", {}).get("id")
    text = message.get("text", "").strip()

    if not chat_id or not user_id or not text:
        return {"ok": True}

    if text in ("/start", "/help"):
        reply = HELP_TEXT

    elif text.startswith("/tr ") or text.startswith("/translate "):
        parts = text.split(maxsplit=3)
        if len(parts) != 4:
            reply = "Shakli: /tr uz en Salom dunyo"
        elif parts[1] not in LANGUAGES or parts[2] not in LANGUAGES:
            reply = "Til kodlari: uz, en, ru, tr"
        elif parts[1] == parts[2]:
            reply = "Ikki xil til tanlang."
        else:
            reply = await translate_text(parts[1], parts[2], parts[3])

    elif text.startswith("/ai "):
        reply = await ai_reply(text[4:].strip())

    elif text.startswith("/task "):
        title = text[6:].strip()
        if not title:
            reply = "Reja matnini yozing: /task Kitob o'qish"
        else:
            with db() as conn:
                cur = conn.execute(
                    "INSERT INTO tasks(user_id,title,created_at) VALUES(?,?,?)",
                    (user_id, title, int(time.time()))
                )
            reply = f"📅 Reja saqlandi! ID: {cur.lastrowid}"

    elif text == "/tasks":
        with db() as conn:
            rows = conn.execute(
                "SELECT id,title,done FROM tasks WHERE user_id=? ORDER BY id DESC",
                (user_id,)
            ).fetchall()
        reply = "📅 KUN TARTIBI\n\n" + (
            "\n".join(
                f"{'✅' if r['done'] else '▫️'} {r['id']}. {r['title']}"
                for r in rows
            ) if rows else "Hozircha rejalar yo'q."
        )

    elif text.startswith("/note "):
        body = text[6:].strip()
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO notes(user_id,body,created_at) VALUES(?,?,?)",
                (user_id, body, int(time.time()))
            )
        reply = f"📝 Yozuvingiz saqlandi! ID: {cur.lastrowid}"

    elif text == "/notes":
        with db() as conn:
            rows = conn.execute(
                "SELECT id,body FROM notes WHERE user_id=? ORDER BY id DESC LIMIT 20",
                (user_id,)
            ).fetchall()
        reply = "📝 YOZUVLAR DAFTARI\n\n" + (
            "\n\n".join(f"{r['id']}. {r['body']}" for r in rows)
            if rows else "Hozircha yozuvlar yo'q."
        )

    elif text.startswith("/remind "):
        parts = text.split(maxsplit=3)
        due = int(datetime.strptime(
    parts[1] + " " + parts[2],
    "%Y-%m-%d %H:%M"
).replace(tzinfo=ZoneInfo("Asia/Tashkent")).timestamp())
        try:
            if len(parts) != 4:
                raise ValueError()
            from datetime import datetime
            due = int(datetime.strptime(
                parts[1] + " " + parts[2], "%Y-%m-%d %H:%M"
            ).timestamp())
            if due <= int(time.time()):
                reply = "Kelajakdagi sana va vaqtni kiriting."
            else:
                with db() as conn:
                    cur = conn.execute(
                        """INSERT INTO reminders
                        (user_id,chat_id,body,due_at)
                        VALUES(?,?,?,?)""",
                        (user_id, chat_id, parts[3], due)
                    )
                reply = f"🔔 Eslatma saqlandi! ID: {cur.lastrowid}"
        except ValueError:
            reply = (
                "Eslatma shakli:\n"
                "/remind 2026-12-20 18:30 Dars qilish"
            )

    else:
        reply = calculator(text)
        if reply is None:
            reply = (
                "Xabaringizni oldim! ✨\n\n"
                "Buyruqlar ro'yxati: /help"
            )

    await send_message(chat_id, reply)
    return {"ok": True}
