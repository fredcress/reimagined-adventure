"""Premium Bonds prizes kept beyond NS&I's six months, and the rate of return.

NS&I's prize checker only goes back six draws, so every check is merged into
DATA_DIR/premium_bonds.json: the prizes, and which draw months have been seen
(a month with no prize still counts towards the return). Bond numbers are
unique, so a prize is the same prize whichever holder or check found it.

The rate is against a notional holding (PREMIUM_BONDS_HOLDING): prizes in the
covered draws / holding, scaled to a year. Prizes are tax-free.
"""

import json
import logging
import os
from datetime import date
from pathlib import Path

log = logging.getLogger("kitchen.bonds")

WINDOWS = ((6, "6 months"), (12, "12 months"))
CHECK_COVERS = 6  # draws in NS&I's "last six months"


def month(d: date) -> str:
    return d.isoformat()[:7]


def months_back(latest: str, n: int) -> list[str]:
    """'2026-12', 3 -> ['2026-10', '2026-11', '2026-12']."""
    y, m = int(latest[:4]), int(latest[5:7])
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def latest_draw(result: dict, today: date) -> str:
    """The month of the newest draw the check could see.

    A prize in "this month" dates it. With no prize there, assume this month's
    results are out from the 3rd (the draw is on the first working day); a day
    early at worst, and months are only ever added, so it settles on the next check.
    """
    dates = [p["date"] for h in result["holders"] for p in h["latest"] if p["date"]]
    if dates:
        return max(dates)[:7]
    if today.day >= 3:
        return month(today)
    return months_back(month(today), 2)[0]


class BondHistory:
    def __init__(self, path: Path | None):
        self.path = path
        self.prizes: list[dict] = []  # {month, amount, bond, holder, date_text}
        self.months: set[str] = set()  # draw months a check covered
        if path is None or not path.exists():
            return
        try:
            saved = json.loads(path.read_text())
            prizes, months = saved["prizes"], saved["months"]
            if not all(isinstance(p, dict) and isinstance(p.get("amount"), int) for p in prizes):
                raise ValueError("bad 'prizes'")
            self.prizes, self.months = prizes, {str(m) for m in months}
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("ignoring %s: %s", path, e)
            try:  # don't overwrite what might be years of history; set it aside
                os.replace(path, path.with_suffix(".unreadable"))
            except OSError:
                pass

    @staticmethod
    def _key(p: dict) -> tuple:
        return (p.get("bond"), p.get("month") or p.get("date_text"), p["amount"])

    def merge(self, result: dict, today: date) -> None:
        """Add a check's prizes and the draw months it covered, and save."""
        known = {self._key(p) for p in self.prizes}
        for h in result["holders"]:
            for p in h["latest"] + h["six_months"]:
                row = {
                    "month": p["date"][:7] if p["date"] else None,
                    "amount": p["amount"],
                    "bond": p["bond"],
                    "holder": h["label"],
                    "date_text": p.get("date_text"),
                }
                if self._key(row) not in known:
                    known.add(self._key(row))
                    self.prizes.append(row)
        self.prizes.sort(key=lambda p: p["month"] or "", reverse=True)
        self.months |= set(months_back(latest_draw(result, today), CHECK_COVERS))
        self._save()

    def returns(self, holding: float | None) -> dict:
        """Totals (and, with a holding, annualised rates) over 6, 12 months and all tracked draws."""
        if not self.months:
            return {"since": None, "windows": []}
        latest = max(self.months)
        out = []
        for n, label in (*WINDOWS, (None, "Since tracking")):
            span = set(months_back(latest, n)) if n else self.months
            covered = len(span & self.months)
            won = [p for p in self.prizes if p["month"] in span or (n is None and p["month"] is None)]
            total = sum(p["amount"] for p in won)
            if out and covered == out[-1]["months"]:
                continue  # not enough history yet for a longer window to say anything new
            out.append({
                "label": label,
                "months": covered,
                "total": total,
                "prizes": len(won),
                "rate": round(total / holding * 12 / covered * 100, 2) if holding and covered else None,
            })
        return {"since": min(self.months), "latest": latest, "windows": out}

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"prizes": self.prizes, "months": sorted(self.months)}, indent=1))
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("couldn't save %s: %s", self.path, e)
