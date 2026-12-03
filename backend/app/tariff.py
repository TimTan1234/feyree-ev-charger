"""Electricity tariff (TNB domestic Time-of-Use) and per-session cost tracking.

Energy is attributed to the ToU period in which it was delivered: every increase of the
session energy DP is booked at the rate valid *at that moment*, so a session that
crosses 22:00 is split correctly between Peak and Off-Peak.
"""
from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml

log = logging.getLogger(__name__)

Period = Literal["peak", "offpeak", "flat"]


def _hhmm(s: str) -> dtime:
    h, m = str(s).split(":")
    return dtime(int(h), int(m))


@dataclass
class Tariff:
    currency: str = "RM"
    timezone: str = "Asia/Kuala_Lumpur"
    mode: Literal["tou", "flat"] = "tou"
    tier: str = "le_1500"
    energy_rates_sen: dict[str, dict[str, float]] = field(default_factory=dict)
    flat_rates_sen: dict[str, float] = field(default_factory=dict)
    additional_sen_per_kwh: dict[str, float] = field(default_factory=dict)
    afa_sen_by_month: dict[str, float] = field(default_factory=dict)  # "YYYY-MM" -> sen/kWh
    afa_default_sen: float = 0.0
    tax_percent: float = 0.0
    peak_start: dtime = dtime(14, 0)
    peak_end: dtime = dtime(22, 0)
    peak_weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)
    public_holidays: frozenset[date] = frozenset()
    source: Path | None = None

    # ------------------------------------------------------------- loading
    @classmethod
    def load(cls, path: Path) -> Tariff:
        if not path.exists():
            log.warning("tariff file %s not found — cost display disabled", path)
            return cls(mode="flat", source=None)
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
        ph = doc.get("peak_hours") or {}
        t = cls(
            currency=str(doc.get("currency", "RM")),
            timezone=str(doc.get("timezone", "Asia/Kuala_Lumpur")),
            mode=doc.get("mode", "tou"),
            tier=str(doc.get("tier", "le_1500")),
            energy_rates_sen={k: {p: float(r) for p, r in v.items()} for k, v in (doc.get("energy_rates_sen") or {}).items()},
            flat_rates_sen={k: float(v) for k, v in (doc.get("flat_rates_sen") or {}).items()},
            additional_sen_per_kwh={k: float(v or 0) for k, v in (doc.get("additional_sen_per_kwh") or {}).items()},
            afa_sen_by_month={str(k): float(v) for k, v in (doc.get("afa_sen_by_month") or {}).items()},
            afa_default_sen=float(doc.get("afa_default_sen") or 0),
            tax_percent=float(doc.get("tax_percent") or 0),
            peak_start=_hhmm(ph.get("start", "14:00")),
            peak_end=_hhmm(ph.get("end", "22:00")),
            peak_weekdays=tuple(int(d) for d in doc.get("peak_weekdays", [0, 1, 2, 3, 4])),
            public_holidays=frozenset(date.fromisoformat(str(d)) for d in doc.get("public_holidays") or []),
            source=path,
        )
        ZoneInfo(t.timezone)  # validate early
        return t

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    # ------------------------------------------------------------- periods
    def period_at(self, ts: float) -> Period:
        if self.mode != "tou":
            return "flat"
        local = datetime.fromtimestamp(ts, self.tz)
        if local.date() in self.public_holidays or local.weekday() not in self.peak_weekdays:
            return "offpeak"
        return "peak" if self.peak_start <= local.time() < self.peak_end else "offpeak"

    def next_change(self, ts: float) -> tuple[float, Period] | None:
        """Unix time of the next period switch after ``ts`` and the period it switches to."""
        if self.mode != "tou":
            return None
        current = self.period_at(ts)
        day0 = datetime.fromtimestamp(ts, self.tz).date()
        for d in range(0, 10):
            day = day0 + timedelta(days=d)
            for t in (self.peak_start, self.peak_end):
                cand = datetime.combine(day, t, self.tz).timestamp()
                if cand > ts and (p := self.period_at(cand)) != current:
                    return cand, p
        return None

    # ------------------------------------------------------------- rates
    def energy_rate_sen(self, period: Period) -> float:
        if period == "flat" or self.mode != "tou":
            return self.flat_rates_sen.get(self.tier, 0.0)
        return self.energy_rates_sen.get(self.tier, {}).get(period, 0.0)

    @property
    def additional_sen(self) -> float:
        return sum(self.additional_sen_per_kwh.values())

    def month_key(self, ts: float) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%Y-%m")

    def afa_sen(self, month: str) -> float:
        return self.afa_sen_by_month.get(month, self.afa_default_sen)

    def total_rate_sen(self, period: Period, month: str | None = None) -> float:
        """All-in sen/kWh for ``period`` in ``month`` (energy + additional + AFA, plus tax)."""
        month = month or self.month_key(time.time())
        return (self.energy_rate_sen(period) + self.additional_sen + self.afa_sen(month)) * (1 + self.tax_percent / 100)

    @property
    def enabled(self) -> bool:
        return self.source is not None and self.total_rate_sen("peak" if self.mode == "tou" else "flat") > 0

    def describe(self, ts: float | None = None) -> dict[str, Any]:
        periods: list[Period] = ["peak", "offpeak"] if self.mode == "tou" else ["flat"]
        month = self.month_key(time.time() if ts is None else ts)
        return {
            "enabled": self.enabled,
            "currency": self.currency,
            "timezone": self.timezone,
            "mode": self.mode,
            "tier": self.tier,
            "peak_start": self.peak_start.strftime("%H:%M"),
            "peak_end": self.peak_end.strftime("%H:%M"),
            "peak_weekdays": list(self.peak_weekdays),
            "energy_rate_sen": {p: self.energy_rate_sen(p) for p in periods},
            "total_rate_sen": {p: round(self.total_rate_sen(p, month), 4) for p in periods},
            "additional_sen_per_kwh": self.additional_sen_per_kwh,
            "afa_month": month,
            "afa_sen": self.afa_sen(month),
            "tax_percent": self.tax_percent,
        }


class CostTracker:
    """Books session-energy increments into ToU periods and prices them."""

    def __init__(self, tariff: Tariff, daily_path: Path | None = None):
        self.tariff = tariff
        self.kwh: dict[tuple[str, str], float] = {}  # (period, "YYYY-MM") -> kWh
        self.last_energy: float | None = None
        self.estimated = False
        self.daily_path = daily_path
        self._daily_last_energy: float | None = None
        self.daily: dict[str, dict[str, Any]] = {}
        if daily_path is not None:
            try:
                self.daily = json.loads(daily_path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                log.exception("cannot load daily charging history")

    def _record_day(self, kwh: float, ts: float) -> None:
        path = self.daily_path
        if path is None:
            return
        tariff = self.tariff
        day = datetime.fromtimestamp(ts, tariff.tz).date().isoformat()
        row = self.daily.get(day)
        if row is not None and not kwh:
            return
        if row is None:
            row = self.daily[day] = {"kwh": 0.0, "cost": 0.0, "currency": tariff.currency}
        row["kwh"] += kwh
        if kwh and row["cost"] is not None:
            if not tariff.enabled or row["currency"] != tariff.currency:
                row["cost"] = None
            else:
                rate = tariff.total_rate_sen(tariff.period_at(ts), tariff.month_key(ts))
                row["cost"] += kwh * rate / 100
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.daily), encoding="utf-8")
            temp.replace(path)
        except OSError:
            log.exception("cannot save daily charging history")

    def _daily_snapshot(self, ts: float) -> list[dict[str, Any]]:
        today = datetime.fromtimestamp(ts, self.tariff.tz).date()
        days = [(today - timedelta(days=offset)).isoformat() for offset in range(27, -1, -1)]
        return [
            {"date": day, **self.daily.get(day, {"kwh": None, "cost": None, "currency": self.tariff.currency})}
            for day in days
        ]

    def _book(self, kwh: float, ts: float) -> None:
        key = (self.tariff.period_at(ts), self.tariff.month_key(ts))
        self.kwh[key] = self.kwh.get(key, 0.0) + kwh

    def update(self, session_energy_kwh: float | None, ts: float | None = None, *, connected: bool = True) -> None:
        if not connected:
            self._daily_last_energy = None
        if session_energy_kwh is None:
            return
        ts = time.time() if ts is None else ts
        e = float(session_energy_kwh)
        if not math.isfinite(e) or e < 0:
            return
        # A first reading may include energy delivered before startup. Use it only as a baseline.
        if connected:
            previous = self._daily_last_energy
            self._record_day(max(0.0, e - previous) if previous is not None else 0.0, ts)
            self._daily_last_energy = e
        if self.last_energy is None or e < self.last_energy - 1e-9:
            # first observation (e.g. after a backend restart) or a new session (energy reset on unplug)
            self.kwh = {}
            self.estimated = e > 0  # energy delivered before we started watching: booked at the current period
            if e > 0:
                self._book(e, ts)
        elif e > self.last_energy:
            self._book(e - self.last_energy, ts)
        self.last_energy = e

    def snapshot(self, ts: float | None = None) -> dict[str, Any]:
        ts = time.time() if ts is None else ts
        t = self.tariff
        period = t.period_at(ts)
        nxt = t.next_change(ts)
        agg: dict[str, list[float]] = {}  # period -> [kwh, cost]
        for (p, month), k in self.kwh.items():
            a = agg.setdefault(p, [0.0, 0.0])
            a[0] += k
            a[1] += k * t.total_rate_sen(p, month) / 100  # type: ignore[arg-type]
        by_period = {
            p: {"kwh": round(k, 4), "rate_sen": round(c * 100 / k, 4) if k else 0.0, "cost": round(c, 4)}
            for p, (k, c) in agg.items()
        }
        return {
            "enabled": t.enabled,
            "currency": t.currency,
            "mode": t.mode,
            "tier": t.tier,
            "period": period,
            "rate_sen": round(t.total_rate_sen(period, t.month_key(ts)), 4),
            "energy_rate_sen": t.energy_rate_sen(period),
            "next_change_at": nxt[0] if nxt else None,
            "next_period": nxt[1] if nxt else None,
            "daily": self._daily_snapshot(ts),
            "session": {
                "by_period": by_period,
                "kwh": round(sum(self.kwh.values()), 4),
                "cost": round(sum(v["cost"] for v in by_period.values()), 4),
                "estimated": self.estimated,
            },
        }
