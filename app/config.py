"""Settings, read once from environment variables (see .env.example)."""

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or default


def _float(name: str, default: float | None) -> float | None:
    value = _env(name)
    return float(value) if value else default


def _bool(name: str, default: bool) -> bool:
    value = _env(name)
    return default if value is None else value.lower() in ("1", "true", "yes", "on")


def _url(name: str) -> str | None:
    value = _env(name)
    return value.rstrip("/") if value else None


def _clock(name: str) -> str | None:
    """'6:30' or '06:30' -> '06:30'. Times are compared as text, so they must be padded."""
    value = _env(name)
    if not value:
        return None
    try:
        h, m = (int(x) for x in value.split(":"))
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError
    except ValueError:
        raise ValueError(f"{name} must be a time like 23:00, not {value!r}") from None
    return f"{h:02d}:{m:02d}"


@dataclass(frozen=True)
class Appliance:
    name: str
    hours: float
    kwh: float | None  # per cycle; enables a £ saving estimate
    finish: bool = False  # timer sets the end time ("Finish in"), not the start delay


def _duration(text: str) -> float:
    """'4:30' or '4.5' -> 4.5 hours."""
    if ":" in text:
        h, m = text.split(":", 1)
        return int(h or 0) + int(m) / 60
    return float(text)


def _appliances(raw: str | None) -> tuple[Appliance, ...]:
    """'Dishwasher eco=4:30@0.9, Dishwasher quick=2:30, Washer=2:45@1 finish' -> Appliances.

    A trailing 'finish' means the machine's timer sets when it ends ("Finish in"),
    as on Siemens washing machines, rather than how long to wait before starting.
    """
    out = []
    for part in (raw or "").split(","):
        name, sep, spec = part.strip().rpartition("=")
        if not sep or not name.strip():
            continue
        spec, finish = spec.strip(), False
        if spec.lower().endswith("finish"):
            spec, finish = spec[: -len("finish")].strip(), True
        duration, _, kwh = spec.partition("@")
        out.append(
            Appliance(
                name=name.strip(),
                hours=_duration(duration.strip()),
                kwh=float(kwh.lower().removesuffix("kwh")) if kwh.strip() else None,
                finish=finish,
            )
        )
    return tuple(out)


def _money(name: str) -> float | None:
    """'50000', '£50,000' or '50k' -> 50000.0."""
    value = (_env(name) or "").lower().replace("£", "").replace(",", "").replace(" ", "")
    if not value:
        return None
    try:
        amount = float(value[:-1]) * 1000 if value.endswith("k") else float(value)
    except ValueError:
        raise ValueError(f"{name} must be an amount in pounds like 50000, not {_env(name)!r}") from None
    return amount if amount > 0 else None


def _bond_holders(raw: str | None) -> tuple[tuple[str, str], ...]:
    """'12345678' or 'Fred=12345678, Sam=87654321' -> ((label, holder's number), ...)."""
    out = []
    for part in (raw or "").split(","):
        label, sep, number = part.strip().rpartition("=")
        number = "".join(number.split())
        if number:
            out.append((label.strip() if sep else "", number))
    return tuple(out)


@dataclass(frozen=True)
class Settings:
    tz: str
    demo: bool

    octopus_api_key: str | None
    octopus_account: str | None
    octopus_mpan: str | None
    octopus_serial: str | None
    octopus_api_url: str


    seerr_url: str | None
    seerr_api_key: str | None
    seerr_allow_requests: bool
    seerr_request_user_id: int | None

    latitude: float | None
    longitude: float | None

    truenas_url: str | None
    truenas_api_key: str | None
    truenas_verify_ssl: bool

    runs_url: str | None  # the runs app, for the running widget
    runs_kiosk_token: str | None

    premium_bonds_holders: tuple[tuple[str, str], ...]  # (label, holder's number)
    premium_bonds_days: int  # the chip shows on days 1..N of the month
    premium_bonds_holding: float | None  # £, notional, for the rate of return

    ntfy_url: str | None
    ntfy_topic: str | None
    ntfy_token: str | None
    ntfy_prices: bool
    ntfy_timers: bool
    ntfy_nas: bool

    screen_off_at_night: bool

    price_cheap: float
    price_expensive: float
    cheapest_windows: tuple[float, ...]
    usage_days: int
    appliances: tuple[Appliance, ...]
    appliance_step_hours: float

    night_start: str | None
    night_end: str | None
    timer_labels: tuple[str, ...]
    data_dir: str  # where the to-do list is saved; mount a volume here

    wifi_ssid: str | None  # guest Wi-Fi shown as a QR code
    wifi_password: str | None
    wifi_security: str  # WPA (also WPA2/WPA3), WEP or nopass
    wifi_hidden: bool

    @property
    def octopus_enabled(self) -> bool:
        return bool(self.octopus_api_key and self.octopus_account)

    @property
    def weather_enabled(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def truenas_enabled(self) -> bool:
        return bool(self.truenas_url and self.truenas_api_key)

    @property
    def runs_enabled(self) -> bool:
        return bool(self.runs_url and self.runs_kiosk_token)

    @property
    def premium_bonds_enabled(self) -> bool:
        return bool(self.premium_bonds_holders)

    @property
    def seerr_enabled(self) -> bool:
        return bool(self.seerr_url and self.seerr_api_key)


def load() -> Settings:
    windows = _env("CHEAPEST_WINDOWS", "1,3")
    return Settings(
        tz=_env("TZ", "Europe/London"),
        demo=_env("DEMO", "0").lower() in ("1", "true", "yes"),
        octopus_api_key=_env("OCTOPUS_API_KEY"),
        octopus_account=_env("OCTOPUS_ACCOUNT"),
        octopus_mpan=_env("OCTOPUS_MPAN"),
        octopus_serial=_env("OCTOPUS_SERIAL"),
        octopus_api_url=_url("OCTOPUS_API_URL") or "https://api.octopus.energy",
        seerr_url=_url("SEERR_URL"),
        seerr_api_key=_env("SEERR_API_KEY"),
        seerr_allow_requests=_bool("SEERR_ALLOW_REQUESTS", True),
        seerr_request_user_id=int(_env("SEERR_REQUEST_USER_ID")) if _env("SEERR_REQUEST_USER_ID") else None,
        latitude=_float("LATITUDE", None),
        longitude=_float("LONGITUDE", None),
        truenas_url=_url("TRUENAS_URL"),
        truenas_api_key=_env("TRUENAS_API_KEY"),
        truenas_verify_ssl=_bool("TRUENAS_VERIFY_SSL", False),
        runs_url=_url("RUNS_URL"),
        runs_kiosk_token=_env("RUNS_KIOSK_TOKEN"),
        premium_bonds_holders=_bond_holders(_env("PREMIUM_BONDS_HOLDERS")),
        premium_bonds_days=max(1, min(31, int(_float("PREMIUM_BONDS_DAYS", 7)))),
        premium_bonds_holding=_money("PREMIUM_BONDS_HOLDING"),
        ntfy_url=_url("NTFY_URL"),
        ntfy_topic=_env("NTFY_TOPIC"),
        ntfy_token=_env("NTFY_TOKEN"),
        ntfy_prices=_bool("NTFY_PRICES", True),
        ntfy_timers=_bool("NTFY_TIMERS", True),
        ntfy_nas=_bool("NTFY_NAS", True),
        screen_off_at_night=_bool("SCREEN_OFF_AT_NIGHT", False),
        price_cheap=_float("PRICE_CHEAP", 15.0),
        price_expensive=_float("PRICE_EXPENSIVE", 25.0),
        cheapest_windows=tuple(float(w) for w in windows.split(",") if w.strip()),
        usage_days=int(_float("USAGE_DAYS", 7)),
        appliances=_appliances(_env("APPLIANCES", "Dishwasher eco=4:30,Dishwasher quick=2:30")),
        appliance_step_hours=max(0.5, _float("APPLIANCE_DELAY_STEP", 1.0)),
        night_start=_clock("NIGHT_START"),
        night_end=_clock("NIGHT_END"),
        timer_labels=tuple(
            x.strip() for x in _env("TIMER_LABELS", "Pasta,Rice,Eggs,Oven,Tea").split(",") if x.strip()
        ),
        data_dir=_env("DATA_DIR", "/data"),
        wifi_ssid=_env("WIFI_SSID"),
        wifi_password=_env("WIFI_PASSWORD"),
        wifi_security=(_env("WIFI_SECURITY", "WPA") or "WPA").upper().replace("NOPASS", "nopass"),
        wifi_hidden=_bool("WIFI_HIDDEN", False),
    )
