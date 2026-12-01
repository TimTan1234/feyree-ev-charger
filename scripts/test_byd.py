#!/usr/bin/env python3
"""test_byd.py — 验证比亚迪账号与 pybyd 接口（独立脚本，不依赖 Web 服务）

用法（项目根目录）:
    pip install pybyd                       # 或使用 backend/.venv
    python scripts/test_byd.py              # 登录 → 列出车辆 → 充电状态（不唤醒）→ 实时数据（会唤醒 T-Box）
    python scripts/test_byd.py --no-wake    # 只读云端缓存，不唤醒车辆
    python scripts/test_byd.py --vin LGXC... --raw   # 指定车辆并打印原始字段
    python scripts/test_byd.py --capabilities   # 车辆支持哪些远程功能（只读配置，不唤醒、不发指令）
    python scripts/test_byd.py --probe      # 登录失败（如 code=3008）时：逐个地区服务器尝试，找到账号所在区域
    python scripts/test_byd.py --base-url https://dilinkappoversea-sg.byd.auto

读取 .env 中的 BYD_USERNAME / BYD_PASSWORD / BYD_COUNTRY_CODE / BYD_LANGUAGE / BYD_TIME_ZONE / BYD_BASE_URL 等
（pybyd 的 BydConfig.from_env() 只读进程环境变量，本脚本会把 .env 里的 BYD_* 载入环境）。
只调用只读接口，不会发送任何车辆控制指令。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# BYD overseas API is split by region: https://dilinkappoversea-<region>.byd.auto
# (hosts that resolve as of 2026-12; order = most likely for South-East Asia first)
PROBE_REGIONS = ["sg", "au", "id", "vn", "jp", "kr", "in", "eu", "br", "mx"]


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("BYD_") and "=" in line:
            k, v = line.split("=", 1)
            v = v.split(" #")[0].strip().strip("'\"")
            if v:
                os.environ.setdefault(k.strip(), v)


def fmt(v) -> str:
    if v is None:
        return "—"
    if hasattr(v, "name") and hasattr(v, "value"):
        return f"{v.name} ({v.value})"
    if isinstance(v, datetime):
        return v.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    return str(v)


def show(title: str, rows: list[tuple[str, object]]) -> None:
    print(f"\n── {title} " + "─" * max(0, 50 - len(title)))
    for k, v in rows:
        print(f"  {k:<26} {fmt(v)}")


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vin", help="指定 VIN（默认 .env 的 BYD_VIN 或账号下第一辆车）")
    ap.add_argument("--no-wake", action="store_true", help="跳过 get_vehicle_realtime（它会唤醒车辆 T-Box）")
    ap.add_argument("--raw", action="store_true", help="打印接口返回的原始字段")
    ap.add_argument("--base-url", help="覆盖 BYD_BASE_URL，例如 https://dilinkappoversea-sg.byd.auto")
    ap.add_argument("--capabilities", action="store_true", help="列出车辆支持的远程功能（只读，不唤醒车辆、不发送指令）")
    ap.add_argument("--probe", action="store_true", help="依次尝试各地区服务器登录，找到账号所在区域后退出")
    args = ap.parse_args()

    load_env(ROOT / ".env")
    try:
        from pybyd import (
            BydAuthenticationError,
            BydClient,
            BydConfig,
            BydDataUnavailableError,
            BydEndpointNotSupportedError,
            BydError,
            BydRateLimitError,
        )
    except ImportError:
        print("未安装 pybyd：pip install pybyd")
        return 2

    if not os.environ.get("BYD_USERNAME") or not os.environ.get("BYD_PASSWORD"):
        print("请在 .env 中设置 BYD_USERNAME 和 BYD_PASSWORD")
        return 2

    if args.probe:
        return await probe(BydClient, BydConfig, BydError)

    config = BydConfig.from_env(**({"base_url": args.base_url} if args.base_url else {}))
    print(f"账号 {config.username[:3]}***  国家/地区 {config.country_code}  语言 {config.language}  时区 {config.time_zone}")
    print(f"接口 {config.base_url}")

    try:
        async with BydClient(config) as client:
            await client.login()
            print("✓ 登录成功")

            vehicles = await client.get_vehicles()
            show(f"绑定车辆（{len(vehicles)}）", [(v.vin, f"{v.brand_name} {v.model_name}  {v.auto_alias}  {v.auto_plate}  {fmt(v.energy_type)}") for v in vehicles])
            if not vehicles:
                return 1
            vin = args.vin or os.environ.get("BYD_VIN") or vehicles[0].vin

            if args.capabilities:
                return await capabilities(client, vin)

            cs = await client.get_charging_status(vin)
            show(
                "充电状态 get_charging_status（云端缓存，不唤醒）",
                [
                    ("soc 电量 %", cs.soc),
                    ("charging_state", cs.charging_state),
                    ("connect_state (插枪)", cs.connect_state),
                    ("is_charging", cs.is_charging),
                    ("time_to_full (分钟)", cs.time_to_full_minutes),
                    ("charge_power", f"{cs.charge_power} {cs.charge_power_unit or ''}" if cs.charge_power is not None else None),
                    ("update_time", cs.update_time),
                ],
            )
            if args.raw:
                print(json.dumps(getattr(cs, "raw", {}), ensure_ascii=False, indent=2, default=str))

            if args.no_wake:
                print("\n已跳过实时数据（--no-wake）")
                return 0

            print("\n正在请求实时数据（会唤醒车辆 T-Box，最多约 30 秒）…")
            try:
                rt = await client.get_vehicle_realtime(vin)
            except BydDataUnavailableError as e:
                print(f"⚠ 车辆未返回实时数据（可能处于深度休眠）：{e}")
                return 0
            show(
                "实时数据 get_vehicle_realtime",
                [
                    ("elec_percent 电量 %", rt.elec_percent),
                    ("endurance_mileage 续航 km", rt.endurance_mileage),
                    ("ev_endurance 续航 km", rt.ev_endurance),
                    ("charging (effective)", getattr(rt, "effective_charging_state", rt.charging_state)),
                    ("full_hour:full_minute", f"{rt.full_hour}:{rt.full_minute}" if rt.full_hour is not None else None),
                    ("charge_power", rt.charge_power),
                    ("online_state", rt.online_state),
                    ("total_mileage 里程 km", rt.total_mileage),
                    ("timestamp", rt.timestamp),
                ],
            )
            if args.raw:
                print(json.dumps(getattr(rt, "raw", {}), ensure_ascii=False, indent=2, default=str))
    except BydAuthenticationError as e:
        print(f"✗ 登录失败：{e}\n  检查 BYD_USERNAME / BYD_PASSWORD，以及 BYD_COUNTRY_CODE 是否与 App 注册地区一致")
        return 1
    except BydRateLimitError as e:
        print(f"✗ 被比亚迪云端限流：{e}（稍后再试）")
        return 1
    except BydEndpointNotSupportedError as e:
        print(f"✗ 该车型/地区不支持此接口：{e}")
        return 1
    except BydError as e:
        print(f"✗ 比亚迪接口错误（{type(e).__name__}）：{e}\n  若持续失败，可能需要调整 BYD_BASE_URL")
        return 1
    return 0


async def capabilities(client, vin: str) -> int:
    from pybyd.models.command_gating import evaluate_all_command_gates

    caps = await client.get_vehicle_capabilities(vin, force_refresh=True)
    print(f"\n能力来源：{caps.source}")
    flags = {k: v for k, v in caps.model_dump().items() if isinstance(v, bool) or v is None}
    flags.pop("vin", None)
    show("车辆配置中的功能开关（True=支持 / False=不支持 / None=未知）", sorted(flags.items()))
    learn = await client._vehicle_fun_learn_info_for(vin)
    shared, perms = client._guest_permissions_for(vin)
    print(f"\n  共享车辆（Family & friends）: {shared}")
    verdicts = evaluate_all_command_gates(caps, learn_info=learn, is_shared=shared, guest_permissions=perms)
    print("\n── 远程指令可用性（pybyd 指令网关判定） ─────────────────────")
    for v in verdicts:
        mark = "✓" if v.supported else "✗"
        print(f"  {mark} {v.command.name:<16} {v.command.value:<20} {v.reason}")
    print(f"\n  function_nos: {sorted(caps.function_nos)}")
    return 0


async def probe(BydClient, BydConfig, BydError) -> int:
    """Try a login on each regional host; stop at the first success. Prints only result codes."""
    print("逐个地区服务器尝试登录（只登录，不读取车辆数据）…\n")
    for region in PROBE_REGIONS:
        url = f"https://dilinkappoversea-{region}.byd.auto"
        try:
            async with BydClient(BydConfig.from_env(base_url=url)) as client:
                await asyncio.wait_for(client.login(), 30)
                vehicles = await client.get_vehicles()
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {region:<3} {url:<42} {type(e).__name__}: {str(e)[:90]}")
            continue
        print(f"  ✓ {region:<3} {url:<42} 登录成功，{len(vehicles)} 辆车")
        print(f"\n在 .env 中设置：\nBYD_BASE_URL={url}")
        return 0
    print("\n所有地区都登录失败。确认能用同一邮箱/密码登录 BYD App（不是 DiLink 车机账号），或尝试修改 BYD_COUNTRY_CODE。")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
