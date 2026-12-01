#!/usr/bin/env python3
"""discover_dp.py — 回家后连接真实充电桩，实时打印所有 DP 变化，辅助补全 config/dp_mapping.yaml

用法示例（在项目根目录）:
    # 读取 .env 中的 DEVICE_ID / DEVICE_IP / LOCAL_KEY / PROTOCOL_VERSION
    python scripts/discover_dp.py

    # 局域网扫描，找设备 IP 和协议版本（需要 UDP 6666/6667 广播可达）
    python scripts/discover_dp.py --scan

    # 显式指定参数
    python scripts/discover_dp.py --id xxxx --ip 192.168.1.50 --key 'abcd...' --version 3.4

    # 写入一个 DP 后继续监听（用于核对停止指令等，例如 124=CloseCharging）
    python scripts/discover_dp.py --set 124=CloseCharging

    # 同时把每条变化以 JSON Lines 写入文件，方便事后分析
    python scripts/discover_dp.py --log dp_trace.jsonl

建议的核对流程:
    1. 启动脚本 → 2. 拔枪/插枪/在涂鸦 App 里启动、停止、改电流、设延时 →
    3. 观察哪个 DP 变化 → 4. Ctrl+C 退出时脚本会打印汇总和未映射 DP 的 YAML 片段。

注意：涂鸦设备通常只允许一个局域网 TCP 连接，运行本脚本前请先停止 Web 服务（docker compose stop）。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

try:
    import tinytuya
except ImportError:  # pragma: no cover
    sys.exit("缺少依赖: pip install tinytuya pyyaml")

ROOT = Path(__file__).resolve().parents[1]
C = {"dim": "\033[2m", "b": "\033[1m", "g": "\033[32m", "y": "\033[33m", "c": "\033[36m", "r": "\033[31m", "x": "\033[0m"}
if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
    C = {k: "" for k in C}


# ----------------------------------------------------------------------------- config
def load_dotenv(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.split(" #")[0].strip().strip("'\"")
    return env


def load_mapping(path: Path) -> dict[str, dict[str, Any]]:
    """dp_id -> {key, code, scale, unit, verified}; tolerates missing PyYAML / file."""
    try:
        import yaml
    except ImportError:
        print(f"{C['y']}未安装 PyYAML，跳过 DP 名称标注{C['x']}")
        return {}
    if not path.exists():
        return {}
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, dict[str, Any]] = {}
    for key, spec in (doc.get("dps") or {}).items():
        spec = spec or {}
        if spec.get("dp_id") is not None:
            out[str(spec["dp_id"])] = {"key": key, **spec}
        for sk, sv in spec.items():  # composite entries like last_session_log.start_time_dp
            if sk.endswith("_dp") and sv is not None:
                out[str(sv)] = {"key": f"{key}.{sk[:-3]}", "type": "string", "verified": spec.get("verified", True)}
    return out


def parse_value(text: str) -> Any:
    try:
        return json.loads(text)  # 16 -> int, true -> bool, "x" -> str
    except json.JSONDecodeError:
        return text


# ----------------------------------------------------------------------------- formatting
def annotate(dp: str, value: Any, mapping: dict[str, dict[str, Any]]) -> str:
    m = mapping.get(dp)
    if not m:
        return f"{C['y']}(未映射){C['x']}"
    label = m["key"]
    scale = m.get("scale") or 1
    if isinstance(value, (int, float)) and not isinstance(value, bool) and scale != 1:
        label += f" ≈ {value / scale:g}{m.get('unit') or ''}"
    elif m.get("unit"):
        label += f" [{m['unit']}]"
    if "value_map" in m and isinstance(value, str):
        label += f" → {m['value_map'].get(value, C['y'] + '未知枚举' + C['x'])}"
    if not m.get("verified", False):
        label += f" {C['y']}⚠待核对{C['x']}"
    return f"{C['c']}{label}{C['x']}"


def ts() -> str:
    return time.strftime("%H:%M:%S")


def guess_type(values: list[Any]) -> str:
    if all(isinstance(v, bool) for v in values):
        return "bool"
    if all(isinstance(v, (int, float)) for v in values):
        return "value"
    return "enum" if len({str(v) for v in values}) <= 12 else "string"


# ----------------------------------------------------------------------------- main logic
class Discoverer:
    def __init__(self, args: argparse.Namespace, mapping: dict[str, dict[str, Any]]):
        self.args = args
        self.mapping = mapping
        self.current: dict[str, Any] = {}
        self.seen: dict[str, list[Any]] = {}
        self.change_count: dict[str, int] = {}
        self.logfile = open(args.log, "a", encoding="utf-8") if args.log else None
        self.running = True

    def record(self, dps: dict[str, Any], *, initial: bool = False) -> None:
        for dp, val in sorted(dps.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
            dp = str(dp)
            old = self.current.get(dp, "<none>")
            if not initial and old == val:
                continue
            self.current[dp] = val
            seen = self.seen.setdefault(dp, [])
            if val not in seen:
                seen.append(val)
            if not initial:
                self.change_count[dp] = self.change_count.get(dp, 0) + 1
                arrow = f"{C['dim']}{json.dumps(old, ensure_ascii=False)}{C['x']} → {C['b']}{json.dumps(val, ensure_ascii=False)}{C['x']}"
                print(f"{C['dim']}{ts()}{C['x']}  DP {C['g']}{dp:>4}{C['x']}  {arrow}   {annotate(dp, val, self.mapping)}")
            if self.logfile:
                self.logfile.write(json.dumps({"t": time.time(), "dp": dp, "old": old, "new": val}, ensure_ascii=False) + "\n")
                self.logfile.flush()

    def print_table(self) -> None:
        print(f"\n{C['b']}{'DP':>5}  {'值':<28} 映射{C['x']}")
        print("─" * 80)
        for dp in sorted(self.current, key=lambda d: int(d) if d.isdigit() else 0):
            val = json.dumps(self.current[dp], ensure_ascii=False)
            print(f"{C['g']}{dp:>5}{C['x']}  {val:<28} {annotate(dp, self.current[dp], self.mapping)}")
        print(f"{C['dim']}共 {len(self.current)} 个 DP。现在去操作充电桩/App，变化会实时打印。Ctrl+C 结束并输出汇总。{C['x']}\n")

    def connect(self) -> tuple[tinytuya.Device, dict[str, Any]]:
        a = self.args
        dev = tinytuya.Device(a.id, address=a.ip, local_key=a.key, version=float(a.version), persist=True,
                              connection_timeout=5, connection_retry_limit=1, connection_retry_delay=1)
        dev.set_socketTimeout(1)
        status = dev.status()
        if not isinstance(status, dict) or "Error" in status:
            raise ConnectionError(f"status() 失败: {status}  —— 检查 IP / LOCAL_KEY / PROTOCOL_VERSION（3.3/3.4/3.5）")
        dps = status.get("dps") or (status.get("data") or {}).get("dps") or {}
        return dev, dps

    def run(self) -> None:
        backoff = 1.0
        first = True
        while self.running:
            dev = None
            try:
                print(f"{C['dim']}{ts()} 连接 {self.args.ip} (v{self.args.version}) ...{C['x']}")
                dev, dps = self.connect()
                backoff = 1.0
                print(f"{C['g']}{ts()} 已连接{C['x']}")
                self.record(dps, initial=first)
                if first:
                    self.print_table()
                    first = False
                for item in self.args.set or []:
                    dp, _, raw = item.partition("=")
                    value = parse_value(raw)
                    print(f"{C['r']}{ts()} 写入 DP {dp} = {value!r}{C['x']}")
                    dev.set_value(dp, value, nowait=True)
                self.args.set = None
                self.loop(dev)
            except KeyboardInterrupt:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"{C['r']}{ts()} 连接异常: {e}{C['x']}")
            finally:
                if dev is not None:
                    try:
                        dev.close()
                    except Exception:
                        pass
            if self.running:
                print(f"{C['dim']}{backoff:.0f}s 后重连…{C['x']}")
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)

    def loop(self, dev: tinytuya.Device) -> None:
        last_hb = last_poll = last_rx = time.monotonic()
        while self.running:
            now = time.monotonic()
            if now - last_poll >= self.args.poll:
                dev.status(nowait=True)
                last_poll = last_hb = now
            elif now - last_hb >= 10:
                dev.heartbeat(nowait=True)
                last_hb = now
            msg = dev.receive()
            if msg is None:
                if time.monotonic() - last_rx > self.args.poll * 2 + 10:
                    raise ConnectionError("长时间未收到数据")
                continue
            if isinstance(msg, dict) and "Error" in msg:
                raise ConnectionError(msg)
            last_rx = time.monotonic()
            dps = None
            if isinstance(msg, dict):
                dps = msg.get("dps") or (msg.get("data") or {}).get("dps")
            if dps:
                self.record(dps)

    def summary(self) -> None:
        print(f"\n{C['b']}==================== 汇总 ===================={C['x']}")
        print(f"{'DP':>5}  {'变化次数':>6}  观察到的取值")
        for dp in sorted(self.seen, key=lambda d: int(d) if d.isdigit() else 0):
            vals = self.seen[dp]
            shown = ", ".join(json.dumps(v, ensure_ascii=False) for v in vals[:8]) + (" …" if len(vals) > 8 else "")
            print(f"{C['g']}{dp:>5}{C['x']}  {self.change_count.get(dp, 0):>6}  {shown}   {annotate(dp, vals[-1], self.mapping)}")
        unmapped = [dp for dp in self.seen if dp not in self.mapping]
        if unmapped:
            print(f"\n{C['b']}未映射 DP 的 YAML 片段（粘贴到 config/dp_mapping.yaml 的 dps: 下并改名）：{C['x']}")
            for dp in sorted(unmapped, key=lambda d: int(d) if d.isdigit() else 0):
                vals = self.seen[dp]
                t = guess_type(vals)
                print(f"  dp_{dp}:\n    dp_id: \"{dp}\"\n    type: \"{t}\"\n    access: \"ro\"\n    verified: false")
                if t == "enum":
                    print("    allowed_values: " + json.dumps([str(v) for v in vals], ensure_ascii=False))
                print(f"    description: \"观察到: {', '.join(map(str, vals[:5]))}\"")
        if self.logfile:
            self.logfile.close()
            print(f"\n变化记录已保存到 {self.args.log}")


def scan() -> None:
    print("扫描局域网涂鸦设备（约 18 秒）…")
    devices = tinytuya.deviceScan(verbose=False, maxretry=None)
    if not devices:
        print("未发现设备。确认电脑与充电桩在同一网段/VLAN，且 UDP 6666/6667 未被拦截。")
        return
    for ip, d in devices.items():
        print(f"  IP={ip:<16} ID={d.get('gwId') or d.get('id')}  version={d.get('version')}  productKey={d.get('productKey')}")
    print("\nLOCAL_KEY 需要通过 `python -m tinytuya wizard`（涂鸦 IoT 平台账号）获取。")


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    env = {**load_dotenv(ROOT / ".env"), **os.environ}
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--id", default=env.get("DEVICE_ID"))
    p.add_argument("--ip", default=env.get("DEVICE_IP"))
    p.add_argument("--key", default=env.get("LOCAL_KEY"))
    p.add_argument("--version", default=env.get("PROTOCOL_VERSION", "3.4"))
    p.add_argument("--mapping", type=Path, default=ROOT / "config" / "dp_mapping.yaml")
    p.add_argument("--poll", type=float, default=15.0, help="主动查询全部 DP 的间隔（秒）")
    p.add_argument("--set", action="append", metavar="DP=VALUE", help="连接后写入一个 DP，可重复；VALUE 按 JSON 解析")
    p.add_argument("--log", help="把每次变化追加写入 JSON Lines 文件")
    p.add_argument("--scan", action="store_true", help="仅扫描局域网设备后退出")
    args = p.parse_args()

    if args.scan:
        scan()
        return
    missing = [n for n in ("id", "ip", "key") if not getattr(args, n)]
    if missing:
        p.error(f"缺少 {', '.join('--' + m for m in missing)}（或在 .env 中配置 DEVICE_ID/DEVICE_IP/LOCAL_KEY）")
    if args.set:
        print(f"{C['r']}⚠ 将向充电桩写入: {args.set} —— 确认车辆/线缆状态安全。按回车继续，Ctrl+C 取消。{C['x']}")
        input()

    d = Discoverer(args, load_mapping(args.mapping))
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        d.run()
    except KeyboardInterrupt:
        d.running = False
    finally:
        d.summary()


if __name__ == "__main__":
    main()
