"""TuyaLocalChargerProvider — LAN control through ``tinytuya.Device``.

Tuya devices usually accept only ONE local TCP session, and tinytuya is blocking
and not thread-safe. Therefore a single worker thread owns the socket:

* an idle charger gets one short status check per idle interval, with no heartbeats;
* when plugged in, the same socket stays open to receive pushed DP updates;
* control commands are put on a queue and executed by the same thread between
  ``receive()`` calls (no concurrent socket access);
* any error/stale connection closes the socket and reconnects with exponential
  backoff + jitter (``RECONNECT_MIN_DELAY`` .. ``RECONNECT_MAX_DELAY``);
* heartbeats keep the session alive, periodic ``status()`` polls double as a
  liveness check.

Note: while this app is connected, the official Tuya/Smart Life app will usually
fall back to cloud control for the device — that is expected.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import queue
import random
import threading
import time
from typing import Any

import tinytuya

from ..dp_mapping import DpMapping
from ..models import ChargerState, ChargerStatus
from ..settings import Settings
from .base import ChargerError, ChargerProvider, NotConnectedError


class TuyaLocalChargerProvider(ChargerProvider):
    name = "tuya_local"

    def __init__(self, settings: Settings, mapping: DpMapping):
        super().__init__(settings, mapping)
        missing = [n for n in ("device_id", "device_ip", "local_key") if not getattr(settings, n)]
        if missing:
            raise ValueError(f"MOCK_MODE=false 但缺少配置: {', '.join(m.upper() for m in missing)}")
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_evt = threading.Event()
        self._wake = threading.Event()
        self._refresh = threading.Event()
        self._cmd_q: queue.Queue[tuple[dict[str, Any], concurrent.futures.Future]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._dev: tinytuya.Device | None = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._log(
            "info",
            f"连接真实设备 {self.settings.device_ip}:{self.settings.device_port} "
            f"(id={self.settings.device_id[:6]}…, v{self.settings.protocol_version})",
        )
        self._thread = threading.Thread(target=self._run, name="tuya-worker", daemon=True)
        self._thread.start()

    async def stop(self) -> None:
        await super().stop()
        self._stop_evt.set()
        self._wake.set()
        dev = self._dev
        if dev is not None:
            try:
                dev.close()  # unblock receive()
            except Exception:
                pass
        if self._thread is not None:
            await asyncio.to_thread(self._thread.join, 5)

    # ------------------------------------------------------------------ commands
    def request_refresh(self) -> None:
        self._refresh.set()
        self._wake.set()

    async def _send_dps(self, dps: dict[str, Any]) -> None:
        if not self.state.connected or self._stop_evt.is_set():
            raise NotConnectedError("设备未连接，指令未发送")
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self._cmd_q.put((dps, fut))
        op = self.mapping.get("charging_operation")
        if op and op.dp_id in dps:
            self.request_refresh()
        else:
            self._wake.set()  # other writes can use an existing live socket directly
        try:
            await asyncio.wait_for(asyncio.wrap_future(fut), timeout=self.settings.command_timeout)
        except asyncio.TimeoutError as e:
            fut.cancel()
            raise ChargerError("设备响应超时") from e

    # ------------------------------------------------------------------ worker thread
    def _post(self, fn, *args) -> None:
        """Run ``fn(*args)`` on the asyncio loop (thread-safe)."""
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(fn, *args)

    def _run(self) -> None:
        attempt = 0
        while not self._stop_evt.is_set():
            try:
                dev, dps = self._connect()
                attempt = 0
                self._session(dev, dps)
            except Exception as e:  # noqa: BLE001 - any failure => reconnect
                if self._stop_evt.is_set():
                    break
                self._post(self._log, "warning", f"连接异常: {e}")
                self._teardown()
                delay = min(self.settings.reconnect_max_delay, self.settings.reconnect_min_delay * (2**attempt))
                delay *= random.uniform(0.8, 1.2)
                attempt += 1
                self._post(self._log, "info", f"{delay:.1f}s 后重连（第 {attempt} 次）")
                self._stop_evt.wait(delay)
            else:
                # A deliberate idle close preserves the last good state and queued commands.
                self._close_socket()
                if not self._stop_evt.is_set():
                    self._wake.wait(self.settings.idle_poll_interval)
        self._teardown()

    def _connect(self) -> tuple[tinytuya.Device, dict[str, Any]]:
        s = self.settings
        kwargs: dict[str, Any] = dict(
            address=s.device_ip,
            local_key=s.local_key,
            version=s.protocol_version,
            persist=True,
            connection_timeout=5,
            connection_retry_limit=1,
            connection_retry_delay=1,
            port=s.device_port,
        )
        try:
            dev = tinytuya.Device(s.device_id, send_retry_limit=0, **kwargs)
        except TypeError:  # older tinytuya without send_retry_limit
            dev = tinytuya.Device(s.device_id, **kwargs)
        dev.set_socketTimeout(s.socket_timeout)
        self._dev = dev

        dps = self._read_status(dev)
        self._post(self._on_connected, dps)
        return dev, dps

    def _read_status(self, dev: tinytuya.Device) -> dict[str, Any]:
        status = dev.status()
        self._check(status, "status")
        dps = _extract_dps(status)
        if dps is None:
            raise ConnectionError(f"status() 未返回 dps: {status!r}")
        return dps

    def _on_connected(self, dps: dict[str, Any]) -> None:
        self._apply_dps(dps, replace=True)
        self._set_connected(True)

    def _session(self, dev: tinytuya.Device, dps: dict[str, Any]) -> None:
        s = self.settings
        # Keep a worker-local view: _post is asynchronous and pushes may be partial.
        state = self.mapping.build_state(dps, ChargerState(connected=True))
        self._wake.clear()
        self._refresh.clear()  # the initial read also satisfies any pending refresh
        state = self._drain_commands(dev, state)
        last_hb = last_poll = last_rx = time.monotonic()
        stale_after = max(s.poll_interval * 2 + 10, s.heartbeat_interval * 3)
        while state.status != ChargerStatus.IDLE and not self._stop_evt.is_set():
            if self._wake.is_set():
                self._wake.clear()
                if self._refresh.is_set():
                    self._refresh.clear()
                    state = self._update(state, self._read_status(dev))
                    last_hb = last_poll = last_rx = time.monotonic()
                state = self._drain_commands(dev, state)
                continue
            now = time.monotonic()
            if now - last_poll >= s.poll_interval:
                self._check(dev.status(nowait=True), "poll")
                last_poll = last_hb = now
            elif now - last_hb >= s.heartbeat_interval:
                self._check(dev.heartbeat(nowait=True), "heartbeat")
                last_hb = now

            msg = dev.receive()  # blocks ≤ SOCKET_TIMEOUT
            if msg is None:
                if time.monotonic() - last_rx > stale_after:
                    raise ConnectionError(f"{stale_after:.0f}s 内未收到任何数据，判定连接失效")
                continue
            self._check(msg, "receive")
            last_rx = time.monotonic()
            dps = _extract_dps(msg)
            if dps:
                state = self._update(state, dps)

    def _update(self, state: ChargerState, dps: dict[str, Any]) -> ChargerState:
        self._post(self._log, "rx", f"RX {dps}")
        self._post(self._apply_dps, dps)
        return self.mapping.build_state(dps, state)

    def _drain_commands(self, dev: tinytuya.Device, state: ChargerState) -> ChargerState:
        while not self._stop_evt.is_set():
            try:
                dps, fut = self._cmd_q.get_nowait()
            except queue.Empty:
                break
            if fut.cancelled():
                continue
            try:
                # On a short connection consume the reply before closing the socket.
                nowait = state.status != ChargerStatus.IDLE
                if len(dps) == 1:
                    (dp_id, value), = dps.items()
                    result = dev.set_value(dp_id, value, nowait=nowait)
                else:
                    result = dev.set_multiple_values(dps, nowait=nowait)
                self._check(result, "set")
                if update := _extract_dps(result):
                    state = self._update(state, update)
                if not fut.done():
                    fut.set_result(True)
            except Exception as e:  # noqa: BLE001
                if not fut.done():
                    fut.set_exception(ChargerError(f"指令发送失败: {e}"))
                raise
        return state

    def _close_socket(self) -> None:
        dev, self._dev = self._dev, None
        if dev is not None:
            try:
                dev.close()
            except Exception:
                pass

    def _teardown(self) -> None:
        self._close_socket()
        # fail anything still waiting
        while True:
            try:
                _, fut = self._cmd_q.get_nowait()
            except queue.Empty:
                break
            if not fut.done():
                fut.set_exception(NotConnectedError("连接已断开"))
        self._post(self._set_connected, False)

    @staticmethod
    def _check(result: Any, ctx: str) -> None:
        if isinstance(result, dict) and ("Error" in result or "Err" in result):
            raise ConnectionError(f"{ctx}: {result.get('Error')} (Err {result.get('Err')})")


def _extract_dps(msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return None
    if isinstance(msg.get("dps"), dict):
        return msg["dps"]
    data = msg.get("data")
    if isinstance(data, dict) and isinstance(data.get("dps"), dict):
        return data["dps"]
    return None
