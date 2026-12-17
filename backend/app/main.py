from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, Security, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.requests import HTTPConnection

from .dp_mapping import DpMapping
from .charge_timer import ChargeTimer
from .hub import Hub
from .mytnb_billing import BillingSnapshot, MyTNBBilling
from .tariff import Tariff
from .vehicle import VehicleService, create_vehicle_service
from .models import ChargeTimerRequest, CurrentRequest, DurationLimitRequest, ScheduleRequest, TargetSocRequest
from .providers import ChargerError, ChargerProvider, create_provider
from .settings import Settings, get_settings

log = logging.getLogger("charger")
_token_query = re.compile(r"([?&]token=)[^&\s\"']*")


class TokenLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _token_query.sub(r"\1***", record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                _token_query.sub(r"\1***", arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


_token_log_filter = TokenLogFilter()


# ============================================================================ app state
class AppState:
    settings: Settings
    provider: ChargerProvider
    hub: Hub
    vehicle: VehicleService | None
    timer: ChargeTimer
    mytnb: MyTNBBilling


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    for name in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).addFilter(_token_log_filter)
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        mapping = DpMapping.load(settings.dp_mapping_path)
    except PermissionError as e:
        raise SystemExit(
            f"无法读取 {settings.dp_mapping_path}（权限不足，当前 uid={os.getuid()}）。"
            "Docker 部署请在 .env 设置 PUID/PGID 为项目目录属主（`id -u` / `id -g`），"
            "或执行 chmod 755 config && chmod 644 config/*.yaml"
        ) from e
    provider = create_provider(settings, mapping)
    st = AppState()
    tariff = Tariff.load(settings.tariff_path)
    st.settings, st.provider = settings, provider
    st.hub = Hub(provider, settings.history_minutes, tariff, settings.data_dir)
    app.state.charger = st
    log.info("mode=%s mapping=%s", provider.name, settings.dp_mapping_path)
    await provider.start()
    st.timer = ChargeTimer(provider, settings.data_dir / "charge_timer.json", st.hub.push)
    st.hub.timer = st.timer
    await st.timer.start()
    st.vehicle = create_vehicle_service(settings, provider, st.hub.push)
    st.hub.vehicle = st.vehicle
    if st.vehicle is not None:
        log.info("vehicle: %s (%s)", settings.vehicle_name, st.vehicle.provider.name)
        await st.vehicle.start()
    st.mytnb = MyTNBBilling(settings)
    st.mytnb.start()
    try:
        yield
    finally:
        await st.mytnb.stop()
        if st.vehicle is not None:
            await st.vehicle.stop()
        await st.timer.stop()
        await provider.stop()
        st.hub.close()


app = FastAPI(title="Feyree Local Charger", version="1.0.0", lifespan=lifespan)


def charger(request: Request) -> AppState:
    return request.app.state.charger


def token_is_valid(connection: HTTPConnection, token: str) -> bool:
    if not token:
        return True
    auth = connection.headers.get("authorization", "")
    supplied = auth[7:] if auth.lower().startswith("bearer ") else connection.query_params.get("token", "")
    return secrets.compare_digest(supplied.encode("utf-8"), token.encode("utf-8"))


def require_token(request: Request) -> None:
    if not token_is_valid(request, charger(request).settings.api_token):
        raise HTTPException(status_code=401, detail="invalid or missing API token")


@app.exception_handler(ChargerError)
async def _charger_error(_: Request, exc: ChargerError):
    body: dict = {"detail": exc.message}
    headers = {}
    if exc.retry_after is not None:
        body["retry_after"] = exc.retry_after
        headers["Retry-After"] = str(int(exc.retry_after + 0.999))
    return JSONResponse(body, status_code=exc.status_code, headers=headers)


# ============================================================================ REST API
api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])


@app.get("/api/health")
async def health(request: Request):
    st = charger(request)
    return {
        "ok": True,
        "mode": st.provider.name,
        "connected": st.provider.state.connected,
        "ws_clients": st.hub.client_count,
        "auth_required": bool(st.settings.api_token),
    }


@api.get("/config")
async def get_config(request: Request):
    st = charger(request)
    m = st.provider.mapping
    source = st.settings.current_presets or m.current_presets or [8, 10, 13, 16, 32]
    presets = sorted({a for a in source if m.min_current <= a <= m.max_current})
    delay_f = m.first_mapped("delay_hours", "delay_set")
    dur_f = m.get("duration_limit_hours")
    return {
        "mock_mode": st.settings.mock_mode,
        "provider": st.provider.name,
        "current_presets": presets,
        "min_current": m.min_current,
        "max_current": m.max_current,
        "debounce_seconds": st.settings.control_debounce_seconds,
        "delay_strategy": st.settings.delay_strategy,
        "tariff": st.hub.cost.tariff.describe(),
        "vehicle": {"enabled": st.vehicle is not None, "name": st.settings.vehicle_name},
        "device_delay": (
            {"key": delay_f.key, "unit": delay_f.unit, "max": delay_f.max, "verified": delay_f.verified}
            if delay_f is not None else None
        ),
        "duration_limit": (
            {"unit": dur_f.unit, "max": dur_f.max, "verified": dur_f.verified} if dur_f is not None else None
        ),
        "device_profile": m.device_profile,
    }


@api.get("/state")
async def get_state(request: Request):
    st = charger(request)
    await st.provider.get_state()
    return {"state": st.hub.state_dict(), "raw": st.provider.get_raw()}


@api.post("/charge/start")
async def start_charging(request: Request):
    return {"result": await charger(request).provider.start_charging()}


@api.post("/charge/stop")
async def stop_charging(request: Request):
    return {"result": await charger(request).provider.stop_charging()}


@api.post("/charge/current")
async def set_current(body: CurrentRequest, request: Request):
    return {"current_limit_a": await charger(request).provider.set_current(body.amps)}


@api.post("/charge/schedule")
async def set_schedule(body: ScheduleRequest, request: Request):
    return await charger(request).provider.set_delay(body.delay_minutes)


@api.delete("/charge/schedule")
async def cancel_schedule(request: Request):
    await charger(request).provider.cancel_delay()
    return {"ok": True}


@api.get("/charge/timer")
async def get_charge_timer(request: Request):
    return charger(request).timer.snapshot()


@api.put("/charge/timer")
async def set_charge_timer(body: ChargeTimerRequest, request: Request):
    """Software "charge for N minutes then stop" (counts charging time only)."""
    return charger(request).timer.set(body.minutes * 60 if body.minutes else None)


@api.post("/charge/duration-limit")
async def set_duration_limit(body: DurationLimitRequest, request: Request):
    return {"hours": await charger(request).provider.set_duration_limit(body.hours)}


def _vehicle(request: Request) -> VehicleService:
    v = charger(request).vehicle
    if v is None:
        raise HTTPException(status_code=404, detail="车辆功能未启用（BYD_ENABLED=false）")
    return v


@api.get("/vehicle")
async def get_vehicle(request: Request):
    v = charger(request).vehicle
    return v.snapshot() if v else {"enabled": False}


@api.post("/vehicle/refresh")
async def refresh_vehicle(request: Request):
    return await _vehicle(request).refresh()


@api.put("/vehicle/target")
async def set_vehicle_target(body: TargetSocRequest, request: Request):
    return await _vehicle(request).set_target(body.target_soc)


@api.get("/mapping")
async def get_mapping(request: Request):
    return charger(request).provider.mapping.describe()


@api.post("/mapping/reload")
async def reload_mapping(request: Request):
    st = charger(request)
    try:
        mapping = DpMapping.load(st.settings.dp_mapping_path)
    except Exception as e:  # yaml error etc.
        raise HTTPException(status_code=400, detail=f"dp_mapping.yaml 加载失败: {e}") from e
    st.provider.reload_mapping(mapping)
    return mapping.describe()


@api.get("/tariff")
async def get_tariff(request: Request):
    st = charger(request)
    return {"tariff": st.hub.cost.tariff.describe(), "cost": st.hub.cost.snapshot()}


_billing_bearer = HTTPBearer(auto_error=False, scheme_name="BillingBearer")


@app.get("/api/mytnb/billing", response_model=BillingSnapshot, tags=["myTNB"])
async def get_mytnb_billing(
    request: Request,
    response: Response,
    auth: HTTPAuthorizationCredentials | None = Security(_billing_bearer),
) -> BillingSnapshot:
    """Read the latest current-cycle billing snapshot without requesting a cloud refresh."""
    st = charger(request)
    allowed = tuple(filter(None, (st.settings.api_token, st.settings.mytnb_api_token.get_secret_value())))
    if allowed and (auth is None or not any(
        secrets.compare_digest(auth.credentials.encode("utf-8"), token.encode("utf-8")) for token in allowed
    )):
        raise HTTPException(status_code=401, detail="invalid or missing billing token",
                            headers={"WWW-Authenticate": "Bearer"})
    response.headers["Cache-Control"] = "no-store"
    return st.mytnb.snapshot


@api.post("/reload")
async def reload_all(request: Request):
    """Hot-reload config/dp_mapping.yaml and config/tariff.yaml."""
    st = charger(request)
    try:
        tariff = Tariff.load(st.settings.tariff_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"tariff.yaml 加载失败: {e}") from e
    mapping = await reload_mapping(request)
    st.hub.set_tariff(tariff)
    st.provider._publish_state()  # push new cost figures right away
    return {"mapping": mapping, "tariff": tariff.describe()}


@api.post("/mock/{action}")
async def mock_action(action: str, request: Request):
    from .providers.mock import MOCK_ACTIONS, MockChargerProvider

    provider = charger(request).provider
    if not isinstance(provider, MockChargerProvider):
        raise HTTPException(status_code=404, detail="仅 MOCK_MODE=true 时可用")
    if action not in MOCK_ACTIONS:
        raise HTTPException(status_code=400, detail=f"action 必须是 {MOCK_ACTIONS}")
    await provider.mock_action(action)
    return {"ok": True}


app.include_router(api)


# ============================================================================ WebSocket
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    st: AppState = ws.app.state.charger
    if not token_is_valid(ws, st.settings.api_token):
        await ws.close(code=4401)
        return
    await ws.accept()
    q = st.hub.connect()
    await ws.send_json(st.hub.snapshot())

    async def sender():
        while True:
            await ws.send_text(await q.get())

    async def receiver():
        while True:  # handles client pings / detects disconnect
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text('{"type":"pong"}')
            elif msg == "refresh":
                st.provider.request_refresh()

    tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        st.hub.disconnect(q)


# ============================================================================ frontend (SPA)
NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str, request: Request):
    dist: Path = charger(request).settings.frontend_dist.resolve()
    if full_path.startswith(("api/", "ws")):
        raise HTTPException(status_code=404)
    index = dist / "index.html"
    if not index.exists():
        return JSONResponse(
            {"detail": "frontend not built. Run `npm run dev` in frontend/ (dev) or `npm run build`."},
            status_code=404,
        )
    target = (dist / full_path).resolve()
    if full_path and target.is_file() and target.is_relative_to(dist):
        headers = NO_CACHE if target.name in ("sw.js", "manifest.webmanifest") else {}
        return FileResponse(target, headers=headers)
    return FileResponse(index, headers=NO_CACHE)
