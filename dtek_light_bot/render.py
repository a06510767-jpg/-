"""Форматирование графиков в сообщения Telegram (HTML)."""
from __future__ import annotations

from datetime import date, datetime
from html import escape

from dtek import KYIV, REGIONS, RegionData, timeline

WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
ICON = {"on": "🟢", "off": "🔴", "maybe": "🟡"}
LABEL = {"on": "свет есть", "off": "нет света", "maybe": "возможно отключение"}


def hhmm(i: int) -> str:
    return f"{i // 2:02d}:{(i % 2) * 30:02d}"


def intervals(slots: list[str]) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for i, st in enumerate(slots):
        if out and out[-1][2] == st:
            out[-1] = (out[-1][0], i + 1, st)
        else:
            out.append((i, i + 1, st))
    return out


def hours(n_slots: int) -> str:
    h = n_slots / 2
    return f"{h:g} ч"


def hour_bar(slots: list[str]) -> str:
    """24 клетки по часу; 🟠 — час, в котором света нет только полчаса."""
    cells = []
    for h in range(24):
        a, b = slots[2 * h], slots[2 * h + 1]
        if a == b:
            cells.append(ICON.get(a, "⚪"))
        elif "off" in (a, b):
            cells.append("🟠")
        else:
            cells.append("🟡")
    return (
        "<code>00</code> " + "".join(cells[:12]) + "\n"
        "<code>12</code> " + "".join(cells[12:])
    )


def day_title(d: date, today: date) -> str:
    rel = {0: "Сегодня", 1: "Завтра"}.get((d - today).days, "")
    base = f"{d:%d.%m} ({WEEKDAYS[d.weekday()]})"
    return f"{rel}, {base}" if rel else base


def now_status(data: RegionData, group: str, now: datetime) -> str:
    tl = timeline(data, group, now.date())
    cur = next((t for t in tl if t[0] <= now < t[1]), None)
    if not cur:
        return ""

    def when(dt: datetime) -> str:
        return dt.strftime("%H:%M") if dt.date() == now.date() else dt.strftime("%H:%M %d.%m")

    nxt_off = next((t for t in tl if t[0] > now and t[2] == "off"), None)
    if cur[2] == "off":
        return f"⚡ Сейчас: <b>света нет</b> · включат в {when(cur[1])}"
    head = "⚡ Сейчас: свет есть" if cur[2] == "on" else "⚡ Сейчас: возможно отключение"
    if nxt_off:
        return f"{head} · следующее отключение в {when(nxt_off[0])}"
    return f"{head} · отключений больше не запланировано"


def render_day(data: RegionData, group: str, d: date, now: datetime | None = None) -> str:
    now = now or datetime.now(KYIV)
    region_name = REGIONS[data.region][0]
    head = f"💡 <b>{escape(data.group_name(group))}</b> · {escape(region_name)}\n📅 {day_title(d, now.date())}\n"
    slots = data.slots(d, group)
    if not slots:
        return head + "\nГрафика на этот день у ДТЭК пока нет." + footer(data)

    lines = [head, hour_bar(slots), ""]
    ivs = [iv for iv in intervals(slots) if iv[2] != "on"]
    if not ivs:
        lines.append("🟢 Отключений не запланировано")
    for s, e, st in ivs:
        lines.append(f"{ICON[st]} <b>{hhmm(s)}–{hhmm(e)}</b>  {LABEL[st]} ({hours(e - s)})")
    off = slots.count("off")
    if off:
        lines.append(f"\nБез света: <b>{hours(off)}</b> из 24")
    if d == now.date():
        st = now_status(data, group, now)
        if st:
            lines.append(st)
    return "\n".join(lines) + footer(data)


def render_all(data: RegionData, d: date, now: datetime | None = None) -> str:
    now = now or datetime.now(KYIV)
    lines = [f"📊 <b>Все очереди · {escape(REGIONS[data.region][0])}</b>\n📅 {day_title(d, now.date())}\n"]
    day = data.days.get(d)
    if not day:
        return lines[0] + "\nГрафика на этот день у ДТЭК пока нет." + footer(data)
    for g in data.groups:
        slots = day.get(g)
        if not slots:
            continue
        offs = [f"{hhmm(s)}–{hhmm(e)}" for s, e, st in intervals(slots) if st == "off"]
        name = escape(data.group_name(g)).replace("Черга ", "").replace("Очередь ", "")
        txt = ", ".join(offs) if offs else "без отключений"
        lines.append(f"<b>{name}</b>: {txt}")
    return "\n".join(lines) + footer(data)


def footer(data: RegionData) -> str:
    s = f"\n\n📢 <i>{escape(data.attention)}</i>" if data.attention else ""
    s += f"\n\n🕒 Данные ДТЭК: {escape(data.update)}" if data.update else ""
    if data.stale:
        s += "\n⚠️ Сайт ДТЭК сейчас не отвечает — показаны последние полученные данные"
    return s
