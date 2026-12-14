"""Получение и разбор живых графиков отключений с сайтов ДТЭК.

Страница /ua/shutdowns каждого сайта ДТЭК содержит в <script> объект
DisconSchedule.fact (фактический график на сегодня/завтра) и
DisconSchedule.preset (названия очередей и недельный график).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import aiohttp

log = logging.getLogger(__name__)
KYIV = ZoneInfo("Europe/Kyiv")

# ключ -> (название, адрес страницы с графиками)
# Зеркало живых данных ДТЭК (обновляется каждые несколько минут, собирается браузером,
# поэтому не упирается в защиту от ботов на сайтах ДТЭК)
MIRROR = "https://raw.githubusercontent.com/Baskerville42/outage-data-ua/main/data/{}.json"
MIRROR_FILES = {"kem": "kyiv", "krem": "kyiv-region", "oem": "odesa", "dnem": "dnipro"}
MIRROR_MAX_AGE = 3 * 3600  # если зеркало старше 3 ч — пробуем сайт ДТЭК напрямую

REGIONS: dict[str, tuple[str, str]] = {
    "kem": ("Киев", "https://www.dtek-kem.com.ua/ua/shutdowns"),
    "krem": ("Киевская обл.", "https://www.dtek-krem.com.ua/ua/shutdowns"),
    "oem": ("Одесская обл.", "https://www.dtek-oem.com.ua/ua/shutdowns"),
    "dnem": ("Днепропетровская обл.", "https://www.dtek-dnem.com.ua/ua/shutdowns"),
}

# Статус часа у ДТЭК -> статусы двух получасов
HALF = {
    "yes": ("on", "on"),
    "no": ("off", "off"),
    "first": ("off", "on"),      # нет света первые 30 минут
    "second": ("on", "off"),     # нет света вторые 30 минут
    "maybe": ("maybe", "maybe"),
    "mfirst": ("maybe", "on"),
    "msecond": ("on", "maybe"),
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "uk-UA,uk;q=0.9,ru;q=0.8,en;q=0.7",
}


class DtekError(Exception):
    pass


@dataclass
class RegionData:
    region: str
    update: str                                   # "14.12.2026 10:00" — время обновления у ДТЭК
    days: dict[date, dict[str, list[str]]]        # дата -> очередь -> 48 получасовых статусов
    group_names: dict[str, str]
    attention: str = ""                           # объявление ДТЭК на странице
    fetched_at: float = field(default_factory=time.time)
    stale: bool = False

    @property
    def groups(self) -> list[str]:
        gs: set[str] = set()
        for d in self.days.values():
            gs.update(d)
        if not gs:
            gs = set(self.group_names)
        return sorted(gs, key=group_sort_key)

    def group_name(self, g: str) -> str:
        return self.group_names.get(g) or default_group_name(g)

    def slots(self, day: date, group: str) -> list[str] | None:
        return self.days.get(day, {}).get(group)


def group_sort_key(g: str):
    nums = re.findall(r"\d+", g)
    return [int(n) for n in nums] or [999], g


def default_group_name(g: str) -> str:
    return "Очередь " + re.sub(r"^GPV", "", g)


def _extract_js_object(html: str, var: str):
    m = re.search(re.escape(var) + r"\s*=\s*", html)
    if not m:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(html, m.end())
        return obj
    except json.JSONDecodeError:
        return None


def parse_html(html: str, region: str) -> RegionData:
    fact = _extract_js_object(html, "DisconSchedule.fact")
    if not isinstance(fact, dict) or "data" not in fact:
        raise DtekError("на странице нет DisconSchedule.fact (сайт изменился или включилась защита от ботов)")
    preset = _extract_js_object(html, "DisconSchedule.preset") or {}
    return parse_payload(fact, preset, region)


def parse_mirror(obj: dict, region: str) -> RegionData:
    fact = obj.get("fact")
    if not isinstance(fact, dict) or "data" not in fact:
        raise DtekError("в зеркале нет данных fact")
    data = parse_payload(fact, obj.get("preset") or {}, region)
    att = obj.get("attention")
    if isinstance(att, dict):
        data.attention = str(att.get("text") or "").replace("\u200b", "").strip()
    return data


def parse_payload(fact: dict, preset: dict, region: str) -> RegionData:

    days: dict[date, dict[str, list[str]]] = {}
    for ts, groups in (fact.get("data") or {}).items():
        try:
            d = datetime.fromtimestamp(int(ts), KYIV).date()
        except (TypeError, ValueError):
            continue
        day: dict[str, list[str]] = {}
        for g, hours in (groups or {}).items():
            if not isinstance(hours, dict):
                continue
            slots: list[str] = []
            for h in range(1, 25):
                slots.extend(HALF.get(str(hours.get(str(h))), ("maybe", "maybe")))
            day[g] = slots
        days[d] = day

    names = preset.get("sch_names") if isinstance(preset, dict) else None
    group_names = {k: v for k, v in (names or {}).items() if isinstance(v, str)}
    return RegionData(region=region, update=str(fact.get("update") or ""), days=days, group_names=group_names)


class DtekClient:
    """Скачивает страницы ДТЭК с кэшем; при ошибке отдаёт последние полученные данные."""

    def __init__(self, cache_ttl: int = 300, use_playwright: bool = True):
        self.cache_ttl = cache_ttl
        self.use_playwright = use_playwright
        self._cache: dict[str, RegionData] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._session: aiohttp.ClientSession | None = None

    async def close(self):
        if self._session:
            await self._session.close()

    def _sess(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers=HEADERS,
                timeout=aiohttp.ClientTimeout(total=40),
                cookie_jar=aiohttp.CookieJar(),
            )
        return self._session

    async def get(self, region: str, force: bool = False) -> RegionData:
        cached = self._cache.get(region)
        if cached and not cached.stale and not force and time.time() - cached.fetched_at < self.cache_ttl:
            return cached
        lock = self._locks.setdefault(region, asyncio.Lock())
        async with lock:
            cached = self._cache.get(region)
            if cached and not cached.stale and time.time() - cached.fetched_at < min(self.cache_ttl, 60 if force else self.cache_ttl):
                return cached
            try:
                data = await self._fetch(region)
            except Exception as e:
                log.warning("ДТЭК %s: %s", region, e)
                if cached:
                    cached.stale = True
                    return cached
                raise DtekError(str(e)) from e
            self._cache[region] = data
            return data

    async def _fetch(self, region: str) -> RegionData:
        mirror_data: RegionData | None = None
        if region in MIRROR_FILES:
            try:
                mirror_data, age = await self._fetch_mirror(region)
                if age < MIRROR_MAX_AGE:
                    return mirror_data
                log.info("зеркало %s устарело (%d мин) — пробую сайт ДТЭК", region, age // 60)
            except Exception as e:
                log.warning("зеркало %s: %s", region, e)
        try:
            return await self._fetch_site(region)
        except Exception:
            if mirror_data:
                return mirror_data
            raise

    async def _fetch_mirror(self, region: str) -> tuple[RegionData, float]:
        url = MIRROR.format(MIRROR_FILES[region])
        async with self._sess().get(url, params={"t": int(time.time() // 60)}) as r:
            r.raise_for_status()
            obj = json.loads(await r.text())
        data = parse_mirror(obj, region)
        age = 0.0
        try:
            ts = datetime.fromisoformat(str(obj.get("lastUpdated")).replace("Z", "+00:00"))
            age = time.time() - ts.timestamp()
        except ValueError:
            pass
        return data, age

    async def _fetch_site(self, region: str) -> RegionData:
        url = REGIONS[region][1]
        last_err: Exception | None = None
        # 2 попытки: первая часто только выставляет cookie защиты
        for _ in range(2):
            try:
                async with self._sess().get(url) as r:
                    html = await r.text(errors="replace")
                return parse_html(html, region)
            except Exception as e:
                last_err = e
                await asyncio.sleep(1.5)
        if self.use_playwright:
            try:
                html = await _fetch_with_browser(url)
                return parse_html(html, region)
            except ImportError:
                log.info("playwright не установлен — пропускаю браузерный режим")
            except Exception as e:
                last_err = e
        raise DtekError(f"не удалось загрузить {url}: {last_err}")


async def _fetch_with_browser(url: str) -> str:
    """Запасной путь, если сайт отдаёт JS-проверку: настоящий Chromium через Playwright."""
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page(locale="uk-UA", user_agent=HEADERS["User-Agent"])
            await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            try:
                await page.wait_for_function(
                    "() => typeof DisconSchedule !== 'undefined' && DisconSchedule.fact", timeout=30_000
                )
            except Exception:
                pass
            return await page.content()
        finally:
            await browser.close()


def slot_time(day: date, i: int) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=KYIV) + timedelta(minutes=30 * i)


def timeline(data: RegionData, group: str, start_day: date) -> list[tuple[datetime, datetime, str]]:
    """Склеенные интервалы (начало, конец, статус) по всем известным дням начиная с start_day."""
    out: list[tuple[datetime, datetime, str]] = []
    for day in sorted(d for d in data.days if d >= start_day):
        slots = data.slots(day, group)
        if not slots:
            continue
        for i, st in enumerate(slots):
            s, e = slot_time(day, i), slot_time(day, i + 1)
            if out and out[-1][2] == st and out[-1][1] == s:
                out[-1] = (out[-1][0], e, st)
            else:
                out.append((s, e, st))
    return out
