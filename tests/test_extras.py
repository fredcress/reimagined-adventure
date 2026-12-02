from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.sources.truenas import summarise as nas_summary
from app.sources.weather import parse, summarise, view

LONDON = ZoneInfo("Europe/London")


def hours(start, rows):
    return [
        {"time": start + timedelta(hours=i), "temp": t, "pop": p, "precip": mm, "wind": w, "code": 1, "day": True}
        for i, (t, p, mm, w) in enumerate(rows)
    ]


def test_weather_next_rain_and_drying():
    now = datetime(2026, 6, 1, 9, 20, tzinfo=LONDON)
    start = now.replace(minute=0)
    dry = hours(start, [(16, 10, 0, 8)] * 12)
    s = summarise(dry, now, sunset=start + timedelta(hours=11))
    assert s["rain_at"] is None and s["drying"]
    assert s["dry_until"] == start + timedelta(hours=12)

    wet = hours(start, [(16, 10, 0, 8)] * 4 + [(14, 70, 1.2, 8)] * 8)
    s = summarise(wet, now, sunset=start + timedelta(hours=11))
    assert s["rain_at"] == start + timedelta(hours=4)
    assert not s["drying"]

    cold = hours(start, [(6, 0, 0, 8)] * 12)
    assert not summarise(cold, now, sunset=None)["drying"]


def test_weather_parse_and_view_shape():
    body = {
        "current": {"temperature_2m": 12.5, "apparent_temperature": 10.0, "weather_code": 0, "wind_speed_10m": 6, "is_day": 0},
        "hourly": {
            "time": ["2026-06-01T09:00", "2026-06-01T10:00"],
            "temperature_2m": [12, 13],
            "precipitation_probability": [5, 80],
            "precipitation": [0, 1.0],
            "weather_code": [1, 61],
            "wind_speed_10m": [5, 6],
            "is_day": [1, 1],
        },
        "daily": {
            "time": ["2026-06-01"],
            "weather_code": [61],
            "temperature_2m_max": [15],
            "temperature_2m_min": [9],
            "precipitation_probability_max": [80],
            "precipitation_sum": [3.1],
            "sunrise": ["2026-06-01T04:45"],
            "sunset": ["2026-06-01T21:10"],
        },
    }
    fc = parse(body, LONDON)
    assert fc["hourly"][0]["time"].tzinfo is LONDON
    v = view(fc, datetime(2026, 6, 1, 9, 30, tzinfo=LONDON))
    assert v["current"]["icon"] == "night"  # clear but is_day=0
    assert v["rain_at"].startswith("2026-06-01T10:00")
    assert len(v["hourly"]) == 2 and v["hourly"][1]["desc"] == "Light rain"


def test_nas_summary_states():
    ok = nas_summary([{"name": "tank", "status": "ONLINE", "healthy": True, "size": 100, "allocated": 50}], [], {})
    assert ok["state"] == "ok" and ok["pools"][0]["used_pct"] == 50.0

    full = nas_summary([{"name": "tank", "status": "ONLINE", "healthy": True, "size": 100, "allocated": 95}], [], {})
    assert full["state"] == "warn"

    alerts = [
        {"level": "INFO", "formatted": "update available"},
        {"level": "WARNING", "formatted": "SMART warning", "dismissed": False},
        {"level": "CRITICAL", "formatted": "old", "dismissed": True},
    ]
    warn = nas_summary([], alerts, None)
    assert warn["state"] == "warn"
    assert [a["text"] for a in warn["alerts"]] == ["SMART warning", "update available"]

    degraded = nas_summary([{"name": "tank", "status": "DEGRADED", "healthy": False}], [], {})
    assert degraded["state"] == "error"


def test_price_summary_mentions_plunge_and_appliances(monkeypatch):
    import app.main as m
    from app.agile import SLOT, Rate

    start = datetime(2026, 6, 2, tzinfo=LONDON).astimezone(timezone.utc)
    prices = [20.0] * 26 + [-2.0, -1.0] + [20.0] * 20
    slots = [Rate(start + i * SLOT, start + (i + 1) * SLOT, p) for i, p in enumerate(prices)]
    now = start - timedelta(hours=6)
    title, message, tags = m.price_summary(slots, slots, now)
    assert "plunge" in title
    assert "PLUNGE (paid to use): 13:00-14:00, as low as -2.0p" in message
    assert "Dishwasher" in message or not m.S.appliances


def test_seerr_errors_say_who_refused():
    import asyncio

    import httpx
    import pytest

    from app.config import load
    from app.sources.seerr import Seerr

    def handler(request):
        if "count" in request.url.path:
            return httpx.Response(403, json={"message": "You do not have permission to access this endpoint."})
        return httpx.Response(403, text="<html>Access denied</html>", headers={"content-type": "text/html"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            s = Seerr(load(), client)
            s.base = "http://seerr/api/v1"
            with pytest.raises(httpx.HTTPStatusError, match="Seerr says: You do not have permission"):
                await s._get("/request/count")
            with pytest.raises(httpx.HTTPStatusError, match="probably a proxy"):
                await s._get("/request")

    asyncio.run(run())


def test_wifi_payload_escapes():
    from app.wifi import payload

    assert payload("Home", "pa;ss:wd") == r"WIFI:T:WPA;S:Home;P:pa\;ss\:wd;;"
    assert payload("Café, guest", None) == r"WIFI:T:nopass;S:Café\, guest;;"
    assert payload("Hid", "x", "WPA", hidden=True) == "WIFI:T:WPA;S:Hid;P:x;H:true;;"
    assert payload("a\\b", "x") == r"WIFI:T:WPA;S:a\\b;P:x;;"


def test_wifi_qr_cat_in_the_middle():
    import segno

    from app.wifi import LOGO, logo_box, payload, png_size, qr_svg

    text = payload("Kitchen-Guest", "correct-horse-battery")
    svg = qr_svg(text)
    assert b"<image" in svg and b"data:image/png;base64," in svg
    assert b"<image" not in qr_svg(text, logo=None)
    data = LOGO.read_bytes()
    assert png_size(data)[1] > png_size(data)[0]  # cut-out cat is taller than wide
    # Error level H recovers 30% of the code. The cut-out fills ~70% of its
    # box, so a box under 25% of the code keeps the cat well under that.
    for n in range(10, 200, 10):
        width = segno.make("x" * n, error="h", boost_error=False).symbol_size(border=0)[0]
        w, h = logo_box(width, data)
        assert w * h / width**2 < 0.25


def test_night_times_are_padded(monkeypatch):
    from app import config

    monkeypatch.setenv("NIGHT_START", "23:00")
    monkeypatch.setenv("NIGHT_END", "6:30")  # compared as text: unpadded meant "always night"
    assert config.load().night_end == "06:30"
    monkeypatch.setenv("NIGHT_END", "half six")
    import pytest

    with pytest.raises(ValueError, match="NIGHT_END"):
        config.load()


def test_runs_widget_client():
    import asyncio

    import httpx
    import pytest

    from app.sources.runs import Runs

    def handler(request: httpx.Request):
        assert request.url.path == "/api/widget"
        if request.headers.get("x-kiosk-token") != "secret":
            return httpx.Response(401, json={"detail": "bad token"})
        return httpx.Response(200, json={
            "today": "2026-11-11", "week": {"km": 23.4, "runs": 3}, "plan": None,
            "today_session": "oops", "coach_note": None, "surprise": {"x": 1},
        })

    async def get(token):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await Runs("http://nas:8420", token, c).widget()

    w = asyncio.run(get("secret"))
    assert w["week"]["km"] == 23.4 and w["plan"] is None and w["last_run"] is None
    assert w["today_session"] is None and "surprise" not in w  # wrong shapes and unknown keys are dropped
    with pytest.raises(RuntimeError, match="RUNS_KIOSK_TOKEN"):
        asyncio.run(get("wrong"))


def test_premium_bonds_parse_and_client():
    import asyncio

    import httpx
    import pytest

    from app.config import _bond_holders
    from app.sources.premium_bonds import PremiumBonds, parse

    assert _bond_holders(" 1234 5678 ") == (("", "12345678"),)
    assert _bond_holders("Fred=111, Sam = 222,") == (("Fred", "111"), ("Sam", "222"))

    no_win = {"status": "no_win", "header": "Sorry", "history": [{"prize": "0", "bond_number": "0", "date": ""}]}
    assert parse(no_win) == []
    wins = parse({"status": "win", "header": "Congratulations", "history": [
        {"prize": "25", "bond_number": "123AB456789", "date": "2026-11-01"},
        {"prize": "£1,000", "bond_number": "123AB456790", "date": "01/12/2026"},
        {"prize": "50", "bond_number": "123AB456791", "date": "October 2026"},
        {"prize": "25", "bond_number": "x", "date": "who knows"},
    ]})
    assert [p["amount"] for p in wins] == [1000, 25, 50, 25]  # newest first, unknown dates last
    assert wins[2]["date"] == "2026-10-01" and wins[3]["date"] is None and wins[3]["date_text"] == "who knows"
    with pytest.raises(ValueError, match="invalid"):
        parse({"status": "no_win", "header": "Invalid holder's number", "holder_number": "is invalid", "history": []})
    with pytest.raises(ValueError, match="unexpected"):
        parse(["nope"])

    def handler(request: httpx.Request):
        form = dict(httpx.QueryParams(request.content.decode()))
        if form["field_premium_bond_number"] == "html":
            return httpx.Response(200, text="<html>maintenance</html>")
        history = [{"prize": "25", "bond_number": "B1", "date": "2026-12-01"}]
        if form["field_premium_bond_period"] == "last_six_month":
            history.append({"prize": "100", "bond_number": "B2", "date": "2026-09-01"})
        return httpx.Response(200, json={"status": "win", "header": "Congratulations", "history": history})

    async def check(holders):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await PremiumBonds(holders, c).check()

    r = asyncio.run(check((("Fred", "111"), ("Sam", "222"))))
    assert r["total"] == 50 and r["prizes"] == 2 and r["draw"] == "2026-12-01" and r["six_month_total"] == 250
    assert [h["label"] for h in r["holders"]] == ["Fred", "Sam"]
    with pytest.raises(ValueError, match="web page"):
        asyncio.run(check((("", "html"),)))


def test_bond_history_saves_and_rates(tmp_path, monkeypatch):
    from datetime import date

    import pytest

    from app import config
    from app.bond_history import BondHistory, latest_draw, months_back
    from app.sources.premium_bonds import summary

    assert months_back("2026-02", 3) == ["2025-12", "2026-01", "2026-02"]
    for raw, want in (("50000", 50000), ("£50,000", 50000), ("50k", 50000), ("", None)):
        monkeypatch.setenv("PREMIUM_BONDS_HOLDING", raw)
        assert config.load().premium_bonds_holding == want
    monkeypatch.setenv("PREMIUM_BONDS_HOLDING", "lots")
    with pytest.raises(ValueError, match="PREMIUM_BONDS_HOLDING"):
        config.load()

    def prize(amount, bond, d):
        return {"amount": amount, "bond": bond, "date": d, "date_text": None}

    dec = summary([{"label": None, "latest": [prize(25, "B1", "2026-12-01")],
                    "six_months": [prize(25, "B1", "2026-12-01"), prize(100, "B2", "2026-08-01")]}])
    none = summary([{"label": None, "latest": [], "six_months": []}])
    assert latest_draw(dec, date(2026, 12, 1)) == "2026-12"
    assert latest_draw(none, date(2026, 12, 2)) == "2026-11"  # results not out yet
    assert latest_draw(none, date(2026, 12, 5)) == "2026-12"

    path = tmp_path / "premium_bonds.json"
    h = BondHistory(path)
    h.merge(dec, date(2026, 12, 2))
    h.merge(dec, date(2026, 12, 3))  # same prizes again: no duplicates
    assert [p["bond"] for p in h.prizes] == ["B1", "B2"]
    r = h.returns(12000)
    assert r["since"] == "2026-07" and [w["label"] for w in r["windows"]] == ["6 months"]  # 12 would say the same
    assert r["windows"][0]["total"] == 125 and r["windows"][0]["rate"] == round(125 / 12000 * 2 * 100, 2)

    # A year later, from a fresh process: the old prizes are still there and NS&I's six months are added.
    later = summary([{"label": None, "latest": [], "six_months": [prize(50, "B3", "2027-10-01")]}])
    h = BondHistory(path)
    h.merge(later, date(2027, 12, 10))
    assert [p["bond"] for p in h.prizes] == ["B3", "B1", "B2"]
    windows = {w["label"]: w for w in h.returns(None)["windows"]}
    assert "12 months" not in windows  # Jan-Jun 2027 never seen: same six draws as "6 months"
    assert windows["6 months"]["total"] == 50
    assert windows["Since tracking"]["total"] == 175 and windows["Since tracking"]["months"] == 12
    assert windows["Since tracking"]["rate"] is None  # no holding set

    path.write_text("{broken")
    assert BondHistory(path).prizes == [] and path.with_suffix(".unreadable").exists()
