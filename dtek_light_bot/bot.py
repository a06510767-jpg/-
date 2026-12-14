"""Telegram-бот графиков отключений света по живым данным ДТЭК."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from dotenv import load_dotenv

from dtek import KYIV, REGIONS, DtekClient, DtekError, RegionData, timeline
from render import render_all, render_day
from storage import Storage

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bot")

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "bot.db")
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "300"))      # как часто перечитывать сайт ДТЭК
REMIND_CHOICES = [0, 15, 30, 60]

db = Storage(DB_PATH)
dtek = DtekClient(cache_ttl=POLL_SECONDS)
dp = Dispatcher()

BTN_TODAY, BTN_TOMORROW, BTN_ALL, BTN_SETTINGS = "💡 Сегодня", "📅 Завтра", "📊 Все очереди", "⚙️ Настройки"
MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=BTN_TODAY), KeyboardButton(text=BTN_TOMORROW)],
              [KeyboardButton(text=BTN_ALL), KeyboardButton(text=BTN_SETTINGS)]],
    resize_keyboard=True,
)
DTEK_ERR = "😔 Не удалось получить данные с сайта ДТЭК. Попробуйте через пару минут."


def now() -> datetime:
    return datetime.now(KYIV)


def ikb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=c) for t, c in row] for row in rows]
    )


def regions_kb() -> InlineKeyboardMarkup:
    return ikb([[(name, f"reg:{key}")] for key, (name, _) in REGIONS.items()])


def groups_kb(data: RegionData) -> InlineKeyboardMarkup:
    rows, row = [], []
    for g in data.groups:
        label = data.group_name(g).replace("Черга ", "").replace("Очередь ", "")
        row.append((label, f"grp:{data.region}:{g}"))
        if len(row) == 5:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([("« Другой регион", "regions")])
    return ikb(rows)


def schedule_kb(day_offset: int) -> InlineKeyboardMarkup:
    other = ("📅 Завтра", "show:1") if day_offset == 0 else ("💡 Сегодня", "show:0")
    return ikb([[("🔄 Обновить", f"show:{day_offset}"), other]])


def settings_text_kb(chat_id: int) -> tuple[str, InlineKeyboardMarkup]:
    u = db.get_user(chat_id)
    data_line = "не выбрана"
    if u and u.region:
        data_line = f"{REGIONS[u.region][0]}, {u.grp.replace('GPV', 'очередь ')}"
    remind = f"за {u.remind_min} мин" if u and u.remind_min else "выкл"
    text = (
        "⚙️ <b>Настройки</b>\n\n"
        f"📍 {data_line}\n"
        f"🔔 Сообщать об изменении графика: {'вкл' if u and u.notify else 'выкл'}\n"
        f"⏰ Напоминать до отключения: {remind}"
    )
    kb = ikb([
        [("📍 Сменить регион / очередь", "regions")],
        [(f"🔔 Изменения графика: {'вкл ✅' if u and u.notify else 'выкл'}", "toggle_notify")],
        [(f"⏰ Напоминание: {remind}", "cycle_remind")],
    ])
    return text, kb


async def schedule_text(chat_id: int, day_offset: int) -> tuple[str, InlineKeyboardMarkup | None]:
    u = db.get_user(chat_id)
    if not u or not u.region:
        return "Сначала выберите регион 👇", regions_kb()
    try:
        data = await dtek.get(u.region)
    except DtekError:
        return DTEK_ERR, schedule_kb(day_offset)
    n = now()
    return render_day(data, u.grp, n.date() + timedelta(days=day_offset), n), schedule_kb(day_offset)


# ---------------- обработчики ----------------

@dp.message(CommandStart())
async def cmd_start(m: Message):
    u = db.get_user(m.chat.id)
    if u and u.region:
        await m.answer("С возвращением! 👋", reply_markup=MENU)
        text, kb = await schedule_text(m.chat.id, 0)
        await m.answer(text, reply_markup=kb)
        return
    await m.answer(
        "👋 Привет! Я показываю <b>графики отключений света</b> по живым данным с сайтов ДТЭК, "
        "сообщаю, когда график меняется, и напоминаю перед отключением.\n\nВыберите регион:",
        reply_markup=regions_kb(),
    )


@dp.message(Command("today"))
@dp.message(F.text == BTN_TODAY)
async def cmd_today(m: Message):
    text, kb = await schedule_text(m.chat.id, 0)
    await m.answer(text, reply_markup=kb)


@dp.message(Command("tomorrow"))
@dp.message(F.text == BTN_TOMORROW)
async def cmd_tomorrow(m: Message):
    text, kb = await schedule_text(m.chat.id, 1)
    await m.answer(text, reply_markup=kb)


@dp.message(Command("all"))
@dp.message(F.text == BTN_ALL)
async def cmd_all(m: Message):
    u = db.get_user(m.chat.id)
    if not u or not u.region:
        await m.answer("Сначала выберите регион 👇", reply_markup=regions_kb())
        return
    try:
        data = await dtek.get(u.region)
    except DtekError:
        await m.answer(DTEK_ERR)
        return
    n = now()
    await m.answer(render_all(data, n.date(), n))
    if (n.date() + timedelta(days=1)) in data.days:
        await m.answer(render_all(data, n.date() + timedelta(days=1), n))


@dp.message(Command("settings"))
@dp.message(F.text == BTN_SETTINGS)
async def cmd_settings(m: Message):
    text, kb = settings_text_kb(m.chat.id)
    await m.answer(text, reply_markup=kb)


@dp.message(Command("stop"))
async def cmd_stop(m: Message):
    db.delete_user(m.chat.id)
    await m.answer("Подписка удалена. Чтобы начать заново — /start")


@dp.callback_query(F.data == "regions")
async def cb_regions(c: CallbackQuery):
    await c.message.edit_text("Выберите регион:", reply_markup=regions_kb())
    await c.answer()


@dp.callback_query(F.data.startswith("reg:"))
async def cb_region(c: CallbackQuery):
    region = c.data.split(":", 1)[1]
    if region not in REGIONS:
        await c.answer()
        return
    await c.answer("Загружаю данные ДТЭК…")
    try:
        data = await dtek.get(region)
    except DtekError:
        await c.message.edit_text(DTEK_ERR, reply_markup=regions_kb())
        return
    url = REGIONS[region][1]
    await c.message.edit_text(
        f"📍 <b>{REGIONS[region][0]}</b>\n\nВыберите свою очередь (подочередь).\n"
        f"Не знаете её? Узнайте по адресу на <a href=\"{url}\">сайте ДТЭК</a>.",
        reply_markup=groups_kb(data),
        disable_web_page_preview=True,
    )


@dp.callback_query(F.data.startswith("grp:"))
async def cb_group(c: CallbackQuery):
    _, region, grp = c.data.split(":", 2)
    if region not in REGIONS:
        await c.answer()
        return
    db.set_group(c.message.chat.id, region, grp)
    await c.answer("Сохранено ✅")
    await c.message.edit_text(
        f"✅ Готово! Ваша очередь: <b>{grp.replace('GPV', '')}</b> ({REGIONS[region][0]}).\n"
        "Я сообщу, если график изменится, и напомню за 30 минут до отключения (меняется в ⚙️ Настройках)."
    )
    await c.message.answer("Меню внизу 👇", reply_markup=MENU)
    text, kb = await schedule_text(c.message.chat.id, 0)
    await c.message.answer(text, reply_markup=kb)


@dp.callback_query(F.data.startswith("show:"))
async def cb_show(c: CallbackQuery):
    text, kb = await schedule_text(c.message.chat.id, int(c.data.split(":")[1]))
    try:
        await c.message.edit_text(text, reply_markup=kb)
        await c.answer()
    except TelegramBadRequest:  # текст не изменился
        await c.answer("Без изменений")


@dp.callback_query(F.data == "toggle_notify")
async def cb_toggle(c: CallbackQuery):
    u = db.get_user(c.message.chat.id)
    if u:
        db.update(u.chat_id, notify=int(not u.notify))
    text, kb = settings_text_kb(c.message.chat.id)
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data == "cycle_remind")
async def cb_remind(c: CallbackQuery):
    u = db.get_user(c.message.chat.id)
    if u:
        i = REMIND_CHOICES.index(u.remind_min) if u.remind_min in REMIND_CHOICES else 0
        db.update(u.chat_id, remind_min=REMIND_CHOICES[(i + 1) % len(REMIND_CHOICES)])
    text, kb = settings_text_kb(c.message.chat.id)
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


# ---------------- фоновый наблюдатель ----------------

async def safe_send(bot: Bot, chat_id: int, text: str, **kw):
    try:
        await bot.send_message(chat_id, text, **kw)
    except TelegramForbiddenError:  # пользователь заблокировал бота
        db.delete_user(chat_id)
    except Exception as e:
        log.warning("send %s: %s", chat_id, e)


async def watch_tick(bot: Bot):
    n = now()
    today = n.date()
    subs = db.subscribers()
    by_region: dict[str, list] = {}
    for u in subs:
        by_region.setdefault(u.region, []).append(u)

    for region, users in by_region.items():
        try:
            data = await dtek.get(region)
        except DtekError:
            continue
        if data.stale:
            continue

        # 1) изменения графика по каждой очереди
        for grp in {u.grp for u in users}:
            first_time = not db.has_any_hash(region, grp)
            for day in sorted(d for d in data.days if d >= today):
                slots = data.slots(day, grp)
                if not slots:
                    continue
                h = hashlib.md5("".join(slots).encode()).hexdigest()
                old = db.get_hash(region, grp, day.isoformat())
                if old == h:
                    continue
                db.set_hash(region, grp, day.isoformat(), h)
                if first_time or (old is None and day == today):
                    continue
                title = "🆕 Появился график на завтра" if old is None else "⚠️ <b>График изменился!</b>"
                text = title + "\n\n" + render_day(data, grp, day, n)
                for u in users:
                    if u.grp == grp and u.notify:
                        await safe_send(bot, u.chat_id, text)

        # 2) напоминания перед отключением
        for u in users:
            if not u.remind_min:
                continue
            for start, end, st in timeline(data, u.grp, today):
                if st != "off" or not (n < start <= n + timedelta(minutes=u.remind_min)):
                    continue
                key = f"off:{start.isoformat()}"
                if db.mark_sent(u.chat_id, key, start.date().isoformat()):
                    mins = max(1, round((start - n).total_seconds() / 60))
                    await safe_send(
                        bot, u.chat_id,
                        f"⏰ Через ~{mins} мин (в <b>{start:%H:%M}</b>) отключение света "
                        f"до <b>{end:%H:%M}</b>. Зарядите устройства 🔋",
                    )
    db.cleanup((today - timedelta(days=2)).isoformat())


async def watcher(bot: Bot):
    while True:
        try:
            await watch_tick(bot)
        except Exception:
            log.exception("watcher")
        await asyncio.sleep(60)


async def main():
    if not BOT_TOKEN:
        raise SystemExit("Укажите BOT_TOKEN в файле .env (токен от @BotFather)")
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.set_my_commands([
        BotCommand(command="today", description="График на сегодня"),
        BotCommand(command="tomorrow", description="График на завтра"),
        BotCommand(command="all", description="Все очереди"),
        BotCommand(command="settings", description="Настройки"),
        BotCommand(command="start", description="Начать / выбрать очередь"),
        BotCommand(command="stop", description="Отписаться"),
    ])
    task = asyncio.create_task(watcher(bot))
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()
        await dtek.close()


if __name__ == "__main__":
    asyncio.run(main())
