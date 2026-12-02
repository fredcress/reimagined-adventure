"""NS&I Premium Bonds: prizes won, looked up by holder's number.

Uses the same request as the prize checker on nsandi.com (no login: the holder's
number only checks prizes, it can't open the account). It is not an official API,
so the reply is read defensively and anything unexpected becomes a clear error.

Periods: "this_month" is the latest draw, "last_six_month" the last six draws.
"""

import asyncio
import re
from datetime import date, datetime

import httpx

URL = "https://www.nsandi.com/premium-bonds-have-i-won-ajax"
PERIODS = ("this_month", "last_six_month")
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %B %Y", "%d %b %Y", "%B %Y", "%b %Y", "%B-%Y", "%b-%Y")


def _day(text: str) -> date | None:
    text = (text or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})", text)  # 2026-12-01T00:00:00...
    return date.fromisoformat(m.group(1)) if m else None


def _amount(value) -> int:
    digits = re.sub(r"[^\d.]", "", str(value or ""))
    try:
        return round(float(digits)) if digits else 0
    except ValueError:
        return 0


def parse(body) -> list[dict]:
    """One reply -> [{'amount', 'bond', 'date'}] for the prizes in it (empty if none)."""
    if not isinstance(body, dict) or "status" not in body:
        raise ValueError("unexpected reply from NS&I")
    header = str(body.get("header") or "")
    if "invalid" in header.lower() or "invalid" in str(body.get("holder_number") or "").lower():
        raise ValueError("NS&I says the holder's number is invalid (check PREMIUM_BONDS_HOLDERS)")
    prizes = []
    for row in body.get("history") or []:
        if not isinstance(row, dict):
            continue
        amount = _amount(row.get("prize"))
        if amount <= 0:
            continue
        d = _day(str(row.get("date") or ""))
        prizes.append({
            "amount": amount,
            "bond": str(row.get("bond_number") or "").strip() or None,
            "date": d.isoformat() if d else None,
            "date_text": None if d else (str(row.get("date") or "").strip() or None),
        })
    prizes.sort(key=lambda p: p["date"] or "", reverse=True)
    return prizes


def summary(results: list[dict]) -> dict:
    """Per-holder results -> the latest draw's total across holders, plus the holders."""
    latest = [p for h in results for p in h["latest"]]
    dates = sorted({p["date"] for p in latest if p["date"]})
    return {
        "holders": results,
        "total": sum(p["amount"] for p in latest),
        "prizes": len(latest),
        "draw": dates[-1] if dates else None,
        "six_month_total": sum(p["amount"] for h in results for p in h["six_months"]),
    }


class PremiumBonds:
    def __init__(self, holder_list: tuple[tuple[str, str], ...], client: httpx.AsyncClient):
        self.holders, self.client = holder_list, client

    async def _check(self, number: str, period: str) -> list[dict]:
        resp = await self.client.post(
            URL,
            data={"field_premium_bond_period": period, "field_premium_bond_number": number},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
        )
        resp.raise_for_status()
        try:
            body = resp.json()
        except ValueError:
            raise ValueError("NS&I sent a web page instead of prize results (the checker may have changed)") from None
        return parse(body)

    async def check(self) -> dict:
        results = []
        for label, number in self.holders:  # one holder at a time: be gentle with NS&I
            latest, six = await asyncio.gather(*(self._check(number, p) for p in PERIODS))
            results.append({"label": label or None, "latest": latest, "six_months": six})
        return summary(results)
