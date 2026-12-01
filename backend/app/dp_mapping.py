"""DP (Data Point) mapping layer.

Business logic never references Tuya DP numbers directly. Everything goes
through :class:`DpMapping`, which is loaded from ``config/dp_mapping.yaml``:

* ``decode()``      raw ``dps`` dict (``{"102": 2389, ...}``) -> logical values
* ``build_state()`` logical values -> :class:`ChargerState`
* ``encode()``      logical value -> ``(dp_id, raw_value)`` for writing to the device
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .models import ChargerState, ChargerStatus

log = logging.getLogger(__name__)

# 涂鸦标准充电桩 work_state 枚举 -> 业务状态（yaml 里可用 value_map 覆盖）
DEFAULT_WORK_STATE_MAP: dict[str, str] = {
    "charger_free": "idle",
    "charger_insert": "plugged_in",
    "charger_free_fault": "fault",
    "charger_wait": "waiting",
    "charger_charging": "charging",
    "charger_pause": "paused",
    "charger_end": "finished",
    "charger_fault": "fault",
}

# logical key -> ChargerState attribute (numeric / simple fields)
STATE_FIELD_MAP: dict[str, str] = {
    "voltage_a": "voltage_v",
    "current_a": "current_a",
    "power_kw": "power_kw",
    "temperature": "temperature_c",
    "energy_session_kwh": "session_energy_kwh",
    "energy_once_kwh": "last_energy_kwh",
    "total_energy_kwh": "total_energy_kwh",
    "current_limit_a": "current_limit_a",
}


# decoded into dedicated ChargerState attributes; everything else lands in device_info
CONSUMED_KEYS = set(STATE_FIELD_MAP) | {"charging_duration", "device_state", "work_state", "fault"}


@dataclass
class DpField:
    key: str
    dp_id: str | None
    code: str = ""
    type: str = "value"
    access: str = "ro"
    scale: float = 1
    unit: str | None = None
    verified: bool = False
    description: str = ""
    value_map: dict[str, str] = field(default_factory=dict)
    allowed_values: list[str] = field(default_factory=list)
    commands: dict[str, Any] = field(default_factory=dict)
    min: float | None = None
    max: float | None = None
    presets: list[int] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)  # bitmap: name of bit n

    def bit_names(self, value: int) -> list[str]:
        return [self.labels[i] if i < len(self.labels) else f"bit{i}" for i in range(max(int(value).bit_length(), 0)) if value >> i & 1]

    @property
    def mapped(self) -> bool:
        return self.dp_id is not None

    @property
    def writable(self) -> bool:
        return self.access == "rw"

    # ---------------------------------------------------------------- decode
    def decode(self, raw: Any) -> Any:
        if raw is None:
            return None
        try:
            if self.type == "value":
                scale = self.scale or 1
                val = float(raw) / scale
                return int(val) if scale == 1 and float(raw).is_integer() else round(val, 3)
            if self.type == "bool":
                return bool(raw)
            if self.type == "bitmap":
                return int(raw)
            if self.type == "enum":
                return str(raw)
            return raw
        except (TypeError, ValueError):
            log.warning("DP %s (%s): cannot decode %r as %s", self.dp_id, self.key, raw, self.type)
            return raw

    # ---------------------------------------------------------------- encode
    def encode(self, value: Any) -> Any:
        if self.type == "value":
            if self.min is not None:
                value = max(self.min, value)
            if self.max is not None:
                value = min(self.max, value)
            return int(round(float(value) * (self.scale or 1)))
        if self.type == "bool":
            return bool(value)
        if self.type == "bitmap":
            return int(value)
        return value

    def to_public(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "dp_id": self.dp_id,
            "code": self.code,
            "type": self.type,
            "access": self.access,
            "scale": self.scale,
            "unit": self.unit,
            "verified": self.verified,
            "description": self.description,
            "value_map": self.value_map,
            "commands": self.commands,
            "labels": self.labels,
        }


class DpMapping:
    def __init__(self, fields: dict[str, DpField], device_profile: dict[str, Any], source: Path | None = None):
        self.fields = fields
        self.device_profile = device_profile
        self.source = source
        self.by_dp: dict[str, DpField] = {f.dp_id: f for f in fields.values() if f.dp_id is not None}

    # ------------------------------------------------------------- loading
    @classmethod
    def load(cls, path: Path) -> DpMapping:
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
        return cls.from_dict(doc, source=path)

    @classmethod
    def from_dict(cls, doc: dict[str, Any], source: Path | None = None) -> DpMapping:
        fields: dict[str, DpField] = {}
        for key, spec in _expand_composites(doc.get("dps") or {}):
            dp_id = spec.get("dp_id")
            fields[key] = DpField(
                key=key,
                dp_id=str(dp_id) if dp_id is not None else None,
                code=spec.get("code", key),
                type=spec.get("type", "value"),
                access=spec.get("access", "ro"),
                scale=spec.get("scale") or 1,
                unit=spec.get("unit"),
                verified=bool(spec.get("verified", False)),
                description=spec.get("description", ""),
                value_map={str(k): str(v) for k, v in (spec.get("value_map") or {}).items()},
                allowed_values=list(spec.get("allowed_values") or []),
                commands=dict(spec.get("commands") or {}),
                min=spec.get("min"),
                max=spec.get("max"),
                presets=[int(x) for x in spec.get("presets") or []],
                labels=[str(x) for x in spec.get("labels") or []],
            )
        counts = Counter(f.dp_id for f in fields.values() if f.dp_id is not None)
        if dupes := [k for k, f in fields.items() if counts.get(f.dp_id, 0) > 1]:
            log.warning("dp_mapping: duplicate dp_id for keys %s", dupes)
        return cls(fields, doc.get("device_profile") or {}, source)

    # ------------------------------------------------------------- helpers
    def get(self, key: str) -> DpField | None:
        """Return field only if it is mapped to a real DP."""
        f = self.fields.get(key)
        return f if f is not None and f.mapped else None

    @property
    def max_current(self) -> int:
        f = self.fields.get("current_limit_a")
        if f is not None and f.max is not None:
            return int(f.max)
        return int(self.device_profile.get("max_current_a", 32))

    @property
    def min_current(self) -> int:
        f = self.fields.get("current_limit_a")
        return int(f.min) if f is not None and f.min is not None else 6

    @property
    def current_presets(self) -> list[int]:
        f = self.fields.get("current_limit_a")
        return list(f.presets) if f is not None else []

    def first_mapped(self, *keys: str) -> DpField | None:
        for k in keys:
            if (f := self.get(k)) is not None:
                return f
        return None

    def encode(self, key: str, value: Any) -> tuple[str, Any]:
        f = self.get(key)
        if f is None:
            raise KeyError(f"DP '{key}' is not mapped in dp_mapping.yaml")
        return f.dp_id, f.encode(value)  # type: ignore[return-value]

    def reverse_enum(self, key: str, normalized: str) -> str | None:
        """Normalized status -> raw enum string (used by the mock)."""
        f = self.fields.get(key)
        if f is None:
            return None
        table = f.value_map or (DEFAULT_WORK_STATE_MAP if key == "work_state" else {})
        for raw, norm in table.items():
            if norm == normalized:
                return raw
        return None

    # ------------------------------------------------------------- decoding
    def decode(self, dps: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for dp_id, raw in dps.items():
            f = self.by_dp.get(str(dp_id))
            if f is not None:
                out[f.key] = f.decode(raw)
        return out

    def build_state(self, dps: dict[str, Any], base: ChargerState | None = None) -> ChargerState:
        decoded = self.decode(dps)
        state = (base or ChargerState()).model_copy(deep=True)

        for key, attr in STATE_FIELD_MAP.items():
            if key in decoded and decoded[key] is not None:
                val = decoded[key]
                setattr(state, attr, int(round(val)) if attr == "current_limit_a" else val)

        if "charging_duration" in decoded:
            state.charge_duration_s = parse_duration(decoded["charging_duration"], self.fields["charging_duration"].unit)

        info = dict(state.device_info)
        for key, val in decoded.items():
            if key not in CONSUMED_KEYS:
                info[key] = val
        state.device_info = info

        state.device_state_raw = decoded.get("device_state", state.device_state_raw)
        state.work_state_raw = decoded.get("work_state", state.work_state_raw)
        if "fault" in decoded:
            state.fault_code = int(decoded["fault"] or 0)
            names = self.fields["fault"].bit_names(state.fault_code)
            state.warnings = [n for n in names if n.startswith("warn")]
            state.faults = [n for n in names if not n.startswith("warn")]

        state.status = self.derive_status(state)
        return state

    def derive_status(self, state: ChargerState) -> ChargerStatus:
        if not state.connected:
            return ChargerStatus.OFFLINE
        if state.faults or (state.fault_code and not state.warnings):
            return ChargerStatus.FAULT  # warn_* bits alone are not a fault

        ds = self.fields.get("device_state")
        if ds and state.device_state_raw is not None:
            norm = ds.value_map.get(state.device_state_raw)
            if norm in ChargerStatus._value2member_map_:
                return ChargerStatus(norm)

        ws = self.fields.get("work_state")
        if state.work_state_raw is not None:
            table = (ws.value_map if ws and ws.value_map else DEFAULT_WORK_STATE_MAP)
            norm = table.get(state.work_state_raw)
            if norm in ChargerStatus._value2member_map_:
                return ChargerStatus(norm)

        if state.power_kw is not None and state.power_kw > 0.05:
            return ChargerStatus.CHARGING
        return ChargerStatus.UNKNOWN

    def describe(self) -> dict[str, Any]:
        return {
            "source": str(self.source) if self.source else None,
            "device_profile": self.device_profile,
            "fields": [f.to_public() for f in self.fields.values()],
        }


def _expand_composites(dps: dict[str, Any]):
    """Yield (key, spec). Entries without ``dp_id`` but with ``<name>_dp`` sub-keys, e.g.

        last_session_log:
          start_time_dp: "127"

    are expanded into read-only string fields ``last_session_log.start_time`` etc.
    """
    for key, spec in dps.items():
        spec = spec or {}
        subs = {k[:-3]: v for k, v in spec.items() if k.endswith("_dp")}
        if "dp_id" not in spec and subs:
            for name, dp_id in subs.items():
                yield f"{key}.{name}", {
                    "dp_id": dp_id,
                    "code": f"{key}.{name}",
                    "type": "string",
                    "access": "ro",
                    "verified": spec.get("verified", True),
                    "description": spec.get("description", ""),
                }
        else:
            yield key, spec


def parse_duration(value: Any, unit: str | None = None) -> int | None:
    """'HH:MM:SS' / 'MM:SS' / number -> seconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        mult = {"min": 60, "h": 3600}.get(unit or "", 1)
        return int(value * mult)
    try:
        parts = [int(p) for p in str(value).strip().split(":")]
    except ValueError:
        return None
    secs = 0
    for p in parts:
        secs = secs * 60 + p
    return secs


def format_duration(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
