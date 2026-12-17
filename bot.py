from __future__ import annotations

import asyncio
import datetime
import io
import json
import logging
import os
import random
import re

import httpx
from PIL import Image, ImageDraw, ImageFont
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

BOT_TOKEN = os.getenv("BOT_TOKEN") or "9199420162:AAEaxmuTZ2rm9QFyX24BHHA2ahsEt7MMOuQ"

BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
FONT_DIR = os.path.join(BASE_DIR, "fonts")

SYSTEM_FONTS = {
    False: [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
    True: [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
}

FONT_URLS = {
    False: "https://raw.githubusercontent.com/matplotlib/matplotlib/main/lib/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf",
    True: "https://raw.githubusercontent.com/matplotlib/matplotlib/main/lib/matplotlib/mpl-data/fonts/ttf/DejaVuSans-Bold.ttf",
}

_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}


def _font_path(bold: bool) -> str | None:
    for p in SYSTEM_FONTS[bold]:
        if os.path.exists(p):
            return p
    os.makedirs(FONT_DIR, exist_ok=True)
    local = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    if os.path.exists(local):
        return local
    try:
        r = httpx.get(FONT_URLS[bold], timeout=30, follow_redirects=True)
        r.raise_for_status()
        with open(local, "wb") as f:
            f.write(r.content)
        return local
    except Exception as e:
        logging.warning("font download failed: %s", e)
        return None


def font(size: int, bold: bool = False):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    path = _font_path(bold)
    f = ImageFont.truetype(path, size) if path else ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


BANKS = {
    "sber": {"name": "Сбербанк", "title": "СберБанк Онлайн", "initials": "С",
             "accent": (33, 161, 74), "head_text": (255, 255, 255)},
    "tbank": {"name": "Т-Банк", "title": "Т-Банк", "initials": "Т",
              "accent": (255, 221, 0), "head_text": (24, 24, 24)},
    "alfa": {"name": "Альфа-Банк", "title": "Альфа-Банк", "initials": "А",
             "accent": (239, 49, 36), "head_text": (255, 255, 255)},
    "vtb": {"name": "ВТБ", "title": "ВТБ Онлайн", "initials": "В",
            "accent": (0, 72, 158), "head_text": (255, 255, 255)},
    "raif": {"name": "Райффайзенбанк", "title": "Райффайзен Банк", "initials": "Р",
             "accent": (255, 214, 0), "head_text": (24, 24, 24)},
    "gazprom": {"name": "Газпромбанк", "title": "Газпромбанк", "initials": "Г",
                "accent": (0, 60, 140), "head_text": (255, 255, 255)},
    "ozon": {"name": "Ozon Банк", "title": "Ozon Банк", "initials": "O",
             "accent": (0, 91, 255), "head_text": (255, 255, 255)},
}

KEYWORDS = {
    "sber": ("сбер", "sber"),
    "tbank": ("т-банк", "тбанк", "тинькофф", "tbank", "tinkoff"),
    "alfa": ("альфа", "alfa"),
    "vtb": ("втб", "vtb"),
    "raif": ("райф", "raiffeisen"),
    "gazprom": ("газпром", "gazprom"),
    "ozon": ("озон", "ozon"),
}


def detect_bank(text: str) -> str:
    t = text.lower()
    for key, words in KEYWORDS.items():
        if any(w in t for w in words):
            return key
    return "sber"


def fmt_amount(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if v == int(v):
        return f"{int(v):,}".replace(",", " ")
    return f"{v:,.2f}".replace(",", " ")


def _fit(d, text: str, fnt, max_w: float) -> str:
    if d.textlength(text, font=fnt) <= max_w:
        return text
    while text and d.textlength(text + "…", font=fnt) > max_w:
        text = text[:-1]
    return text + "…"


def _op_id() -> str:
    return "".join(random.choices("0123456789", k=12))


def render(bank_key: str, data: dict) -> bytes:
    st = BANKS.get(bank_key, BANKS["sber"])
    W, H = 900, 1320
    fg = (20, 22, 26)
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    accent, head_txt = st["accent"], st["head_text"]

    band_h = 170
    d.rectangle([0, 0, W, band_h], fill=accent)
    cx, cy, r = 100, band_h // 2, 42
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=head_txt)
    d.text((cx, cy), st["initials"], font=font(46, True), fill=accent, anchor="mm")
    d.text((170, cy), st["title"], font=font(44, True), fill=head_txt, anchor="lm")

    y = band_h + 56
    d.text((60, y), data.get("status") or "Перевод выполнен", font=font(50, True), fill=fg)
    y += 92
    d.text((60, y), f"{fmt_amount(data.get('amount', 0))} ₽", font=font(84, True), fill=fg)
    y += 126
    d.line([(60, y), (W - 60, y)], fill=(229, 231, 235), width=3)
    y += 40

    rows = [
        ("Отправитель", data.get("sender")),
        ("Получатель", data.get("recipient")),
        ("Банк получателя", st["name"]),
        ("Дата и время", data.get("date")),
        ("Комментарий", data.get("comment")),
    ]
    for label, value in rows:
        if not value or y > H - 240:
            continue
        d.text((60, y), label, font=font(26), fill=(140, 144, 152))
        fv = font(30, True)
        val = _fit(d, str(value), fv, 430)
        vw = d.textlength(val, font=fv)
        d.text((W - 60 - vw, y - 4), val, font=fv, fill=fg)
        y += 72

    fy = H - 168
    d.line([(60, fy), (W - 60, fy)], fill=(229, 231, 235), width=3)
    d.text((60, fy + 30), f"Код операции: {data.get('op_id') or _op_id()}", font=font(26), fill=(150, 154, 160))
    d.text((60, fy + 70), "Чек сформирован автоматически", font=font(24), fill=(170, 174, 180))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def regex_parse(text: str) -> dict:
    t = text.strip()
    bank = detect_bank(t)

    amount = None
    m = re.search(r"(\d[\d\s]{0,11}(?:[.,]\d{1,2})?)", t)
    if m:
        try:
            amount = float(m.group(1).replace(" ", "").replace(",", "."))
        except ValueError:
            amount = None

    md = re.search(r"\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?(?:\s+\d{1,2}:\d{2})?", t)
    date = md.group(0) if md else None

    sender = recipient = comment = None
    ms = re.search(r"\bот\s+([А-ЯЁA-Z][\w\-]+(?:\s+[А-ЯЁA-Z][\w\-]+)?)", t)
    if ms:
        sender = ms.group(1)
    mr = re.search(r"\b(?:до|для|на)\s+([А-ЯЁA-Z][\w\-]+(?:\s+[А-ЯЁA-Z][\w\-]+)?)", t)
    if mr:
        recipient = mr.group(1)
    mc = re.search(r"коммент[а-я]*\s*[:\-]\s*(.+)$", t, re.IGNORECASE)
    if mc:
        comment = mc.group(1).strip()

    return {"bank": bank, "amount": amount, "sender": sender,
            "recipient": recipient, "date": date, "comment": comment}


def _extract_json(s: str) -> dict:
    s = re.sub(r"^```(?:json)?|```$", "", s.strip(), flags=re.MULTILINE).strip()
    i, j = s.find("{"), s.rfind("}")
    if i == -1 or j == -1 or j <= i:
        raise ValueError("no json")
    return json.loads(s[i:j + 1])


async def ai_parse(text: str) -> dict:
    base = os.getenv("AI_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    key = os.getenv("AI_API_KEY")
    model = os.getenv("AI_MODEL", "")
    fallback = regex_parse(text)
    if not key or not model:
        return fallback

    system = (
        "Ты извлекаешь данные для банковского чека. Верни строго JSON без пояснений. "
        f"Ключи: bank (один из: {', '.join(KEYWORDS)}), amount (число), sender (строка), "
        "recipient (строка), date ('ДД.ММ.ГГГГ ЧЧ:ММ' или null), comment (строка или null). "
        "Неуказанные поля — null."
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ],
        "temperature": 0,
    }
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            r = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        parsed = _extract_json(content)
    except Exception as e:
        logging.warning("ai parse failed: %s", e)
        return fallback

    bank = parsed.get("bank")
    if bank not in KEYWORDS:
        bank = detect_bank(text)
    return {
        "bank": bank,
        "amount": parsed.get("amount") or fallback["amount"],
        "sender": parsed.get("sender") or fallback["sender"],
        "recipient": parsed.get("recipient") or fallback["recipient"],
        "date": parsed.get("date") or fallback["date"],
        "comment": parsed.get("comment") or fallback["comment"],
    }


WELCOME = (
    "Привет! Я делаю изображения чеков о переводе.\n\n"
    "• /start — меню\n"
    "• /quick сбер 5000 от Иванов Иван до Петров Пётр — чек одной фразой\n"
    "• /banks — список банков\n"
    "• /cancel — отменить"
)


class Form(StatesGroup):
    amount = State()
    sender = State()
    recipient = State()
    date = State()
    comment = State()


def banks_kb() -> InlineKeyboardMarkup:
    items = list(BANKS.items())
    rows = []
    for i in range(0, len(items), 2):
        rows.append([
            InlineKeyboardButton(text=st["name"], callback_data=f"bank:{key}")
            for key, st in items[i:i + 2]
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def parse_amount(text: str | None):
    if not text:
        return None
    t = text.replace(" ", "").replace(",", ".").replace("₽", "")
    m = re.search(r"\d+(?:\.\d{1,2})?", t)
    try:
        return float(m.group(0)) if m else None
    except ValueError:
        return None


def normalize_date(text: str | None) -> str:
    now = datetime.datetime.now()
    if not text or text.strip() in ("-", "—", "сейчас"):
        return now.strftime("%d.%m.%Y %H:%M")
    m = re.search(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?:\s+(\d{1,2}):(\d{2}))?", text)
    if not m:
        return now.strftime("%d.%m.%Y %H:%M")
    day, month, year, hh, mm = m.groups()
    year = year or str(now.year)
    if len(year) == 2:
        year = "20" + year
    hour = hh or now.strftime("%H")
    minute = mm or now.strftime("%M")
    return f"{int(day):02d}.{int(month):02d}.{year} {int(hour):02d}:{minute}"


def build_receipt(d: dict) -> bytes:
    bank = d.get("bank")
    if bank not in BANKS:
        bank = detect_bank(str(d))
    data = {
        "amount": d.get("amount") or 0,
        "sender": d.get("sender"),
        "recipient": d.get("recipient"),
        "date": normalize_date(d.get("date")),
        "comment": d.get("comment"),
    }
    return render(bank, data)


dp = Dispatcher()


@dp.message(CommandStart())
async def cmd_start(m: Message, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧾 Создать чек", callback_data="new")],
    ])
    await m.answer(WELCOME, reply_markup=kb)


@dp.message(Command("cancel"))
async def cmd_cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Отменено. /start — начать заново.")


@dp.message(Command("banks"))
async def cmd_banks(m: Message):
    names = "\n".join(f"• {s['name']}" for s in BANKS.values())
    await m.answer(f"Доступные банки:\n{names}")


@dp.message(Command("quick"))
async def cmd_quick(m: Message, state: FSMContext):
    text = (m.text or "").partition(" ")[2].strip()
    if not text:
        await m.answer("Формат: /quick сбер 5000 от Иванов Иван до Петров Пётр 12.12.2026 14:30")
        return
    await state.clear()
    parsed = await ai_parse(text)
    png = build_receipt(parsed)
    bank = parsed["bank"]
    await m.answer_photo(
        BufferedInputFile(png, filename="receipt.png"),
        caption=f"Чек · {BANKS[bank]['name']} · {fmt_amount(parsed.get('amount') or 0)} ₽",
    )


@dp.callback_query(F.data == "new")
async def cb_new(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Выбери банк:", reply_markup=banks_kb())
    await cb.answer()


@dp.callback_query(F.data.startswith("bank:"))
async def cb_bank(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":", 1)[1]
    await state.clear()
    await state.update_data(bank=key)
    await state.set_state(Form.amount)
    await cb.message.edit_text(
        f"Банк: <b>{BANKS[key]['name']}</b>\n\nВведи сумму перевода (например, 5000):",
        parse_mode=ParseMode.HTML,
    )
    await cb.answer()


@dp.message(Form.amount)
async def st_amount(m: Message, state: FSMContext):
    amount = parse_amount(m.text)
    if amount is None or amount <= 0:
        await m.answer("Введи сумму числом, например 5000.")
        return
    await state.update_data(amount=amount)
    await state.set_state(Form.sender)
    await m.answer("Отправитель. «-» — пропустить:")


@dp.message(Form.sender)
async def st_sender(m: Message, state: FSMContext):
    v = (m.text or "").strip()
    await state.update_data(sender=None if v in ("-", "—", "") else v)
    await state.set_state(Form.recipient)
    await m.answer("Получатель. «-» — пропустить:")


@dp.message(Form.recipient)
async def st_recipient(m: Message, state: FSMContext):
    v = (m.text or "").strip()
    await state.update_data(recipient=None if v in ("-", "—", "") else v)
    await state.set_state(Form.date)
    await m.answer("Дата и время (например 12.12.2026 14:35). «-» — сейчас:")


@dp.message(Form.date)
async def st_date(m: Message, state: FSMContext):
    await state.update_data(date=normalize_date(m.text))
    await state.set_state(Form.comment)
    await m.answer("Комментарий. «-» — без комментария:")


@dp.message(Form.comment)
async def st_comment(m: Message, state: FSMContext):
    v = (m.text or "").strip()
    data = await state.get_data()
    data["comment"] = None if v in ("-", "—", "") else v
    png = build_receipt(data)
    bank = data.get("bank", "sber")
    await m.answer_photo(
        BufferedInputFile(png, filename="receipt.png"),
        caption=f"Готово · {BANKS[bank]['name']} · {fmt_amount(data.get('amount') or 0)} ₽",
    )
    await state.clear()


@dp.message()
async def fallback(m: Message):
    await m.answer("Не понял. /start — меню, /quick — быстрый чек, /cancel — отмена.")


async def start_health_server():
    """Render требует открытый HTTP-порт, иначе считает сервис упавшим."""
    port = int(os.getenv("PORT", "0") or 0)
    if not port:
        return
    from aiohttp import web

    async def ping(request):
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_get("/", ping)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info("health server on :%s", port)


async def main():
    logging.basicConfig(level=logging.INFO)
    await start_health_server()
    _font_path(False)
    _font_path(True)
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
