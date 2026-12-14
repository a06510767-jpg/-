import asyncio, json, os, sys, tempfile
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DB_PATH"] = tempfile.mktemp(suffix=".db")
os.environ["BOT_TOKEN"] = "x"
from dtek import KYIV, parse_html
import render

def make_html(today_ts, change=False):
    def day(off_hours, extra=None):
        d = {str(h): ("no" if h in off_hours else "yes") for h in range(1, 25)}
        d.update(extra or {})
        return d
    groups = {f"GPV{a}.{b}": day({9, 10, 11}, {"12": "first", "16": "maybe"}) for a in range(1, 7) for b in (1, 2)}
    tomorrow = {g: day({20, 21} if not change else {1, 2, 3}) for g in groups}
    fact = {"data": {str(today_ts): groups, str(today_ts + 86400): tomorrow}, "update": "14.12.2026 10:00", "today": today_ts}
    preset = {"sch_names": {g: "Черга " + g[3:] for g in groups}}
    return f"<html><script>DisconSchedule.preset = {json.dumps(preset)}\nDisconSchedule.fact = {json.dumps(fact)}\n</script></html>"

n = datetime.now(KYIV).replace(hour=7, minute=40, second=0, microsecond=0)
ts = int(datetime(n.year, n.month, n.day, tzinfo=KYIV).timestamp())
data = parse_html(make_html(ts), "kem")
print(render.render_day(data, "GPV3.1", n.date(), n)); print("-----")
print(render.render_all(data, n.date(), n)); print("-----")

import bot
class FakeBot:
    sent = []
    async def send_message(self, chat_id, text, **kw): self.sent.append((chat_id, text))
fb = FakeBot()
cur = {"d": data}
async def fake_get(region, force=False): return cur["d"]
bot.dtek.get = fake_get
bot.now = lambda: n
bot.db.set_group(1, "kem", "GPV3.1")
async def run():
    await bot.watch_tick(fb)           # первый проход: запоминаем, без спама, но напоминание (08:00 через 20 мин)
    print("after tick1:", [t[:60] for _, t in fb.sent])
    await bot.watch_tick(fb)           # повтор — без дублей
    print("after tick2:", len(fb.sent))
    cur["d"] = parse_html(make_html(ts, change=True), "kem")
    await bot.watch_tick(fb)
    print("after change:", fb.sent[-1][1][:120])
asyncio.run(run())
