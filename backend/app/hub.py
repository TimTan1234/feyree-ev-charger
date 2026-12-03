"""Fan-out of provider events to WebSocket clients + short in-memory history."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from pathlib import Path
from typing import Any

from .providers import ChargerProvider
from .tariff import CostTracker, Tariff

log = logging.getLogger(__name__)

HISTORY_STEP_S = 2.0
CLIENT_QUEUE_SIZE = 256


class Hub:
    def __init__(self, provider: ChargerProvider, history_minutes: int, tariff: Tariff, data_dir: Path):
        self.provider = provider
        self.cost = CostTracker(tariff, data_dir / "daily_charging.json")
        self.vehicle: Any = None  # VehicleService | None
        self.timer: Any = None    # ChargeTimer
        self.history: deque[tuple[float, float]] = deque(maxlen=int(history_minutes * 60 / HISTORY_STEP_S))
        self.events: deque[dict[str, Any]] = deque(maxlen=200)
        self._clients: set[asyncio.Queue[str]] = set()
        self._unsubscribe = provider.subscribe(self._on_event)

    # -------------------------------------------------------------- provider events
    def _on_event(self, event: dict[str, Any]) -> None:
        etype = event.get("type")
        if etype == "state":
            data = event["data"]
            self.cost.update(data.get("session_energy_kwh"), data.get("updated_at"), connected=data["connected"])
            data["cost"] = self.cost.snapshot()
            ts, kw = data["updated_at"], data.get("power_kw")
            if kw is not None and (not self.history or ts - self.history[-1][0] >= HISTORY_STEP_S):
                self.history.append((round(ts, 1), round(kw, 3)))
        elif etype == "log":
            self.events.append(event["data"])
        self._broadcast(json.dumps(event, ensure_ascii=False))

    def _broadcast(self, message: str) -> None:
        for q in list(self._clients):
            if q.full():  # slow client: drop oldest
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(message)

    # -------------------------------------------------------------- clients
    def connect(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=CLIENT_QUEUE_SIZE)
        self._clients.add(q)
        return q

    def disconnect(self, q: asyncio.Queue[str]) -> None:
        self._clients.discard(q)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def snapshot(self) -> dict[str, Any]:
        p = self.provider
        return {
            "type": "snapshot",
            "data": {
                "state": self.state_dict(),
                "raw": p.get_raw().model_dump(),
                "history": list(self.history),
                "events": list(self.events),
                "mapping": p.mapping.describe(),
                "vehicle": self.vehicle.snapshot() if self.vehicle else None,
                "timer": self.timer.snapshot() if self.timer else None,
            },
        }

    def push(self, event: dict[str, Any]) -> None:
        """Inject an event from another component (e.g. the vehicle service)."""
        self._on_event(event)

    def state_dict(self) -> dict[str, Any]:
        return {**self.provider.state.model_dump(mode="json"), "cost": self.cost.snapshot()}

    def set_tariff(self, tariff: Tariff) -> None:
        self.cost.tariff = tariff

    def close(self) -> None:
        self._unsubscribe()
