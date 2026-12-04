"""Read-only myTNB billing snapshots shared by the dashboard and API."""
from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, date, datetime
from math import isfinite
from typing import Literal
from zoneinfo import ZoneInfo

from mytnb import MyTNBClient
from mytnb.models import Metric, parse_api_date
from pydantic import BaseModel

from .settings import Settings

log = logging.getLogger(__name__)


class BillReading(BaseModel):
    currency: Literal["MYR"] = "MYR"
    current_cost_rm: float | None = None
    current_usage_kwh: float | None = None
    projected_cost_rm: float | None = None
    cycle_start_date: date | None = None
    fetched_at: datetime


class BillingSnapshot(BaseModel):
    source: Literal["mytnb", "mock"]
    status: Literal["disabled", "configuration_required", "loading", "ready", "stale", "unavailable"]
    reading: BillReading | None = None


def _metric(metrics: list[Metric], key: str) -> float | None:
    for metric in metrics:
        if metric.key == key:
            try:
                value = float(metric.value.replace(",", "").strip())
            except ValueError:
                return None
            return value if isfinite(value) else None
    return None


class MyTNBBilling:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client: MyTNBClient | None = None
        self._task: asyncio.Task[None] | None = None
        self.snapshot = BillingSnapshot(source="mock" if settings.mock_mode else "mytnb", status="disabled")

    def start(self) -> None:
        if not self.settings.mytnb_enabled:
            return
        if not self.settings.mock_mode and not all((
            self.settings.api_token,
            self.settings.mytnb_email,
            self.settings.mytnb_password.get_secret_value(),
            self.settings.mytnb_account_number,
        )):
            self.snapshot.status = "configuration_required"
            log.warning("myTNB billing requires API_TOKEN, MYTNB_EMAIL, MYTNB_PASSWORD and MYTNB_ACCOUNT_NUMBER")
            return
        self.snapshot.status = "loading"
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        await self._close_client()

    async def _close_client(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            try:
                await client.close()
            except Exception as exc:
                log.warning("myTNB client close failed (%s)", type(exc).__name__)

    async def _read_bill(self) -> BillReading:
        settings = self.settings
        if settings.mock_mode:
            return BillReading(
                current_cost_rm=152.40,
                current_usage_kwh=332.1,
                projected_cost_rm=218.70,
                cycle_start_date=datetime.now(ZoneInfo("Asia/Kuala_Lumpur")).date().replace(day=1),
                fetched_at=datetime.now(UTC),
            )
        if self._client is None:
            self._client = await MyTNBClient.login(
                settings.mytnb_email, settings.mytnb_password.get_secret_value(), timeout=20,
            )
        usage = await self._client.get_account_usage_smart(
            settings.mytnb_account_number, is_owner=settings.mytnb_account_is_owner,
        )
        cost = _metric(usage.cost_metrics, "CURRENTCOST")
        if cost is None:
            raise ValueError("myTNB current cost is missing")
        return BillReading(
            current_cost_rm=cost,
            current_usage_kwh=_metric(usage.usage_metrics, "CURRENTUSAGE"),
            projected_cost_rm=_metric(usage.cost_metrics, "PROJECTEDCOST"),
            cycle_start_date=parse_api_date(usage.current_cycle_start_date),
            fetched_at=datetime.now(UTC),
        )

    async def _run(self) -> None:
        while True:
            try:
                reading = await asyncio.wait_for(self._read_bill(), timeout=90)
            except Exception as exc:
                # SDK exceptions can contain upstream response data. Keep account data out of our logs.
                log.warning("myTNB billing refresh failed (%s)", type(exc).__name__)
                self.snapshot.status = "stale" if self.snapshot.reading is not None else "unavailable"
                await self._close_client()
            else:
                self.snapshot = BillingSnapshot(source=self.snapshot.source, status="ready", reading=reading)
            await asyncio.sleep(self.settings.mytnb_poll_interval_seconds)
