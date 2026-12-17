# Feyree 本地充电桩控制台（Mock + 真机双模式）

自托管 Web 应用，通过 **TinyTuya 局域网直连** 控制 Feyree（涂鸦方案）家用交流充电桩，不经过涂鸦云。
手机端 PWA 体验，暗色仪表盘，WebSocket 实时推送。

- 不在家：`MOCK_MODE=true`，用模拟充电桩完整调试 UI 与交互
- 回家后：改 `.env` 切到 `MOCK_MODE=false`，用 `scripts/discover_dp.py` 与页面内的 **DP 调试面板** 核对 DP

## 目录结构

```
.
├── config/dp_mapping.yaml        # 业务字段 ↔ 涂鸦 DP 映射（唯一出现 DP 编号的地方）
├── backend/
│   ├── app/
│   │   ├── main.py               # FastAPI：REST /api/*、WebSocket /ws、托管前端静态文件
│   │   ├── settings.py           # 所有配置（读取 .env）
│   │   ├── dp_mapping.py         # 映射加载 + 编解码（缩放、枚举、状态推导）
│   │   ├── hub.py                # WebSocket 广播 + 功率历史
│   │   ├── models.py
│   │   ├── tariff.py             # TNB ToU 电价与本次费用
│   │   ├── vehicle/              # VehicleProvider（mock / pybyd）+ 轮询与自动停充
│   │   └── providers/
│   │       ├── base.py           # ChargerProvider 接口 + 防抖 / 预约 / 事件推送
│   │       ├── mock.py           # MockChargerProvider：模拟充电物理过程
│   │       └── tuya_local.py     # TuyaLocalChargerProvider：单连接工作线程 + 指数退避重连
│   └── tests/                    # pytest（含一个本地假涂鸦 v3.3 设备，用来端到端测试真机驱动）
├── frontend/                     # React + Vite + TS + Tailwind v4，PWA（manifest + service worker）
├── scripts/discover_dp.py        # 回家用：连真机实时打印所有 DP 变化
├── scripts/test_byd.py           # 验证比亚迪账号：列出 VIN、电量、续航
├── Dockerfile                    # 多阶段：构建前端 → Python 运行时（单容器）
├── docker-compose.yml
└── .env.example
```

## 一、本地 Mock 启动（现在就能用）

### 方式 A：Docker（最简单）

> NAS（群晖 / 威联通 / 飞牛 fnOS 等）上部署时，在 `.env` 里把 `PUID` / `PGID` 设为项目目录的属主（在服务器上运行 `id -u` 和 `id -g` 查看）。
> 容器会以这个用户身份运行，`config/` 和 `data/` 就不会出现 `Permission denied`。

```bash
cp .env.example .env          # 默认 MOCK_MODE=true
docker compose up -d --build
# 打开 http://localhost:8765 ；手机访问 http://<电脑局域网IP>:8765
```

### 方式 B：开发模式（前端热更新）

```bash
# 后端（Python 3.11+）
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
MOCK_SPEED=30 uvicorn app.main:app --reload --port 8765     # MOCK_SPEED=30：电量/时长 30 倍速

# 前端（另开终端，Node 20.19+）
cd frontend
npm install
npm run dev                    # http://localhost:5173，/api 与 /ws 自动代理到 8765
```

后端端口不是 8765 时：`VITE_BACKEND=http://127.0.0.1:XXXX npm run dev`。

运行测试：`cd backend && pytest`

### Mock 里可以测试什么

- 滑动启动 / 停止（也可键盘：聚焦滑块后按 → 键）；5 秒内反向操作会被防抖拦截（HTTP 429）
- 切换电流档位后，电流、功率平滑爬升到新值；电量和时长递增，温度缓慢上升
- 预约：1/2/4/6 小时后，或指定时刻开始；还能设置充电时长上限（到时自动停止）
- 右上角 **⋮** 打开 DP 调试面板 → **Mock** 标签：模拟插枪、拔枪、注入故障、清除故障
- 底部导航：充电 / 监控 / 预约 / 设备（URL hash 会记住当前页，例如 `/#monitor`）
- Mock 也按 `dp_mapping.yaml` 收发原始 DP（例如 `{"124": "OpenCharging"}`，电压按 ×10 编码），
  所以缩放系数写错在 Mock 里就能看出来

## 二、回家切换真机

1. **获取 DEVICE_ID / LOCAL_KEY**（只需一次）
   ```bash
   pip install tinytuya
   python -m tinytuya wizard     # 需要涂鸦 IoT 开发者平台账号并关联 Smart Life / 涂鸦 App
   ```
   注意：在 App 里重新配网后 LOCAL_KEY 会变，需要重新获取。

2. **找 IP 和协议版本**：`python scripts/discover_dp.py --scan`（电脑需和充电桩在同一网段）。
   建议在路由器上给充电桩分配固定 IP。

3. **填写 `.env`**
   ```ini
   MOCK_MODE=false
   DEVICE_ID=...
   DEVICE_IP=192.168.1.50
   LOCAL_KEY=...
   PROTOCOL_VERSION=3.4
   ```

4. **核对 DP**（Web 服务必须先停：设备通常只允许一个局域网 TCP 连接）
   ```bash
   docker compose stop
   python scripts/discover_dp.py --log trace.jsonl
   ```
   然后依次操作：插枪 → 在涂鸦 App 里启动 → 改电流 → 设延时 → 停止 → 拔枪，观察哪些 DP 变化。
   按 Ctrl+C 退出时，脚本会汇总每个 DP 出现过的所有取值，并给出未映射 DP 的 YAML 片段。
   写入单个 DP 做验证：`python scripts/discover_dp.py --set 124=CloseCharging`（会先让你确认）。

5. **重点核对**。所有 DP 的缩放系数和枚举都已经和同型号 feyree-4.3 的物模型核对过。只剩 2 个**行为**需要真机验证（yaml 中 `verified: false`）：

   | 字段 | DP | 要确认什么 |
   |---|---|---|
   | `delay_hours` | 118 `SetDelayTime` | 写入 N（整数小时，0–15，0 = 关闭）后设备是否倒计时、到点自动启动。确认后可设 `DELAY_STRATEGY=device`（不需要联动 DP 14 `work_mode`） |
   | `duration_limit_hours` | 119 `SetDefineTime` | 写入 N 小时（0 = 不限）后是否到时自动停充 |

   已确定的约定：
   - DP 101 固件原样拼写：`no_connet` / `charing` / `wait_charing`。`error` 算故障，`stopusing` 是「已停止 / 停用」，**不算故障**。
   - 启停**只用** DP 124 `ChargingOperation`：`OpenCharging` 启动，`CloseCharging` 停止。`WaitOperation` 是只读的等待状态。
     DP 18 `switch` 在 Feyree 固件中无效，本应用不会写它，也没有回退逻辑。
   - 缩放系数：105 电流、109 功率、112 本次电量都是 ÷10（物模型 `typeSpec.scale` 是小数位数，yaml 的 `scale` = 10^scale）。

6. **启动**：`docker compose up -d`。在页面的 **DP 调试面板** 里实时核对：
   - 每行显示 DP 编号、映射字段（✓ 已核对 / ⚠ 待核对 / 未映射）、原始值、按 scale 解析后的值；刚变化的行会高亮
   - 修改宿主机上的 `config/dp_mapping.yaml` 后，点 **↻ 重载映射** 即可生效（不用重启容器，config 目录以只读方式挂载）

## 配置说明（`.env`）

完整列表与注释见 `.env.example`。常用项：

| 变量 | 默认 | 说明 |
|---|---|---|
| `MOCK_MODE` | `true` | `true` 用模拟设备，`false` 用 TinyTuya 连真机 |
| `CONTROL_DEBOUNCE_SECONDS` | `5` | 两次继电器启停的最小间隔；间隔内同向重复指令被忽略，反向指令返回 429 |
| `CURRENT_PRESETS` | 空 | 留空则用 yaml 中的 `current_limit_a.presets`，超出 min/max 的档位会自动过滤 |
| `DELAY_STRATEGY` | `software` | `software`：后端定时器到点下发启动；`device`：写 DP 118（整数小时 0–15）；`auto`：整小时且已映射时用设备 DP。真机验证 DP 118/119 前保持 `software` |
| `RECONNECT_MIN_DELAY` / `RECONNECT_MAX_DELAY` | `1` / `60` | 断线重连的指数退避区间（带 ±20% 抖动） |
| `IDLE_POLL_INTERVAL` | `120` | 充电桩空闲时的短连接查询间隔，建议 120–300 秒 |
| `POLL_INTERVAL` | `30` | 插枪后长连接上的状态查询间隔，建议 15–30 秒 |
| `HEARTBEAT_INTERVAL` | `10` | 充电桩长连接的心跳间隔（秒），状态查询也会重置心跳计时 |
| `TARIFF_PATH` | `config/tariff.yaml` | 电价配置文件（见下文「费用计算」） |
| `BYD_ENABLED` | `false` | 车辆功能总开关（`.env.example` 中为 `true`，方便 Mock 预览） |
| `BYD_POLL_INTERVAL_SECONDS` | `300` | 插枪 / 充电时读取车辆电量的间隔 |
| `VEHICLE_BATTERY_KWH` | `71.8` | 用于估算到达目标电量的时间（M6 有 55.4 / 71.8 kWh 两种规格） |
| `API_TOKEN` | 空 | 设置后 API 和 WS 都需要令牌；前端会弹出输入框 |
| `MOCK_SPEED` | `1` | Mock 倍速 |

### 真机充电桩的轮询策略

- **未插枪**（`idle`，通常为 DP 101 的 `no_connet`）时，服务每 120 秒查一次状态，查完立即关闭 TCP 连接，期间不发送心跳。主动断开后仍显示上次成功读取的状态。
- **打开控制台、切回前台或返回「充电」页**会即时查一次。待机时执行启停等控制操作会立即连接，先查状态，再通过同一连接下发指令。页面保持打开、浏览器心跳和健康检查都不会额外唤醒充电桩。
- **检测到插枪后**保留连接接收推送，每 30 秒主动查询一次，期间每 10 秒保活。等待充电、正在充电、暂停等状态都会保持连接，直到检测到空闲。故障或状态未知时也保持监测。

没有上述即时查询时，系统通常要等到下一次空闲轮询才能发现插枪，默认最多约 2 分钟。依赖充电桩状态的车辆电量读取和定时停充计时也会相应推迟。此策略只影响真机充电桩，车辆的查询间隔由 `BYD_POLL_INTERVAL_SECONDS` 单独控制。

## 费用计算（TNB 家用 ToU）

电价都在 `config/tariff.yaml` 里配置。改完后在 DP 调试面板点 **↻ 重载配置** 即可生效，不用重启。

- **时段**：Peak 是工作日 14:00–22:00；其余时间、周末、`public_holidays` 里列出的公共假期都是 Off-Peak。时区固定为 `Asia/Kuala_Lumpur`。
- **按电量实际充入的时段计价**：后端每收到一次本次电量（DP 112）的增量，就按当时所在时段计价。所以 21:30 开始、23:00 结束的一次充电，会被正确拆成 Peak 和 Off-Peak 两部分。
- **单价构成**：每 kWh 单价 = 能源费（按 `tier` 选 ≤1500 或 >1500 kWh/月那一档）+ `additional_sen_per_kwh`（容量费、网络费、AFA）+ 可选的 `tax_percent`。
  每月固定的零售费，以及能效回扣（EEI）这类按全屋用电量计算的项目，没有计入。
- **服务中途重启**：如果后端在一次充电中途重启，重启前已经充入的电量会按重启时所在的时段估算，界面上标注「含估算」。
- **「预约 / 电价」页**：显示今天的时段条和各时段单价。处于 Peak 且没在充电时，会出现「等到 Off-Peak 再开始充电」按钮，一键用后端定时器预约到 22:00。
- **「监控 → 每日充电」**：查看最近 28 天的充电量和预估费用。按电价配置的时区分日，费用按记录时的费率计算。历史保存在 `DATA_DIR/daily_charging.json`，从启用后开始累积。

> 表中的数值来自 TNB 2025 年 7 月起的家用电价。请以 TNB 官网或你的电费账单为准，尤其是容量费、网络费和每月变动的 AFA。

### myTNB 全户电费

在服务端 `.env` 设置 `MYTNB_ENABLED=true`、`MYTNB_EMAIL`、`MYTNB_PASSWORD`、`MYTNB_ACCOUNT_NUMBER` 和 `API_TOKEN`。请使用关联了智能电表的 myTNB 合约账号。若该账号以非户主身份关联，设置 `MYTNB_ACCOUNT_IS_OWNER=false`。`MOCK_MODE=true` 时使用模拟账单。

Docker 部署更新代码后，在项目目录运行 `docker compose up -d --build --force-recreate ev-charger`，让容器装载新版前后端和 `.env`。仅重启现有容器不会重新读取 `.env`。

「预约 / 电价」页面显示 TNB 当前账单周期的全户累计用电、累计费用和预计本期账单。账单周期以 TNB 为准。默认每 15 分钟同步一次（`MYTNB_POLL_INTERVAL_SECONDS`，最短 300 秒），数据更新速度取决于 myTNB。费用是 TNB 上报的账期数据，充电桩用电费用仍由本地电价配置单独计算。上游连接要求马来西亚 IP，详情见 [python-mytnb 文档](https://pypi.org/project/python-mytnb/)。

其他项目可设置独立的只读 `MYTNB_API_TOKEN`，通过 HTTPS 调用：

```sh
curl -H "Authorization: Bearer ${MYTNB_API_TOKEN}" https://your-charger.example/api/mytnb/billing
```

`GET /api/mytnb/billing` 也接受充电桩的 `API_TOKEN`。接口返回已同步的快照。可从 `reading` 读取 `current_cost_rm`、`current_usage_kwh`、`projected_cost_rm`、`cycle_start_date` 和 `fetched_at`（UTC）。`status` 区分 `ready`（已同步）、`stale`（更新失败，仍有上次数据）、`unavailable`（暂无可用数据）、`loading`、`configuration_required` 和 `disabled`。`source` 可用来识别 `mock` 模拟账单。

## BYD 车辆电量（pybyd）与目标电量自动停充

通过 [pyBYD](https://github.com/jkaberg/pyBYD) 从比亚迪云端读取车辆电量（SoC）、续航和充电状态，用来实现「充到目标电量自动停充」。
**只用只读接口**：不发任何车辆控制指令，也不需要远程控制 PIN。

### 1. 验证账号（不需要启动 Web 服务）
```bash
# 在 .env 中填写 BYD_USERNAME / BYD_PASSWORD（马来西亚：BYD_COUNTRY_CODE=MY，BYD_TIME_ZONE=Asia/Kuala_Lumpur）
pip install pybyd
python scripts/test_byd.py --no-wake   # 登录 → 列出 VIN → 读取云端缓存电量（不唤醒车辆）
python scripts/test_byd.py             # 再加上 get_vehicle_realtime：elec_percent、续航、充电状态（会唤醒 T-Box）
```
比亚迪海外服务器按地区划分（`https://dilinkappoversea-<区域>.byd.auto`），pybyd 默认用欧洲 `-eu`。**马来西亚账号在 `-sg`**，已验证，`.env.example` 已默认设置。
如果登录报 `code=3008`（密码错误）但 App 能正常登录，多半是地区服务器不对：运行 `python scripts/test_byd.py --probe`，它会逐个地区尝试登录，并告诉你该用哪个 `BYD_BASE_URL`。

### 2. 启用
- `BYD_ENABLED=true`：`MOCK_MODE=true` 时使用模拟的 M6（从 42% 开始，随充电电量上涨）；`MOCK_MODE=false` 时登录比亚迪云端。
- `BYD_ENABLED=false`：完全不加载车辆模块，前端不显示车辆卡片，充电桩照常独立使用。

### 3. 轮询策略（保护车辆 12V 小电瓶）
| 充电桩状态（DP 101） | 行为 |
|---|---|
| `no_connet` 等未插枪状态 | **不自动轮询**。只在服务启动时读 1 次，之后只能手动点「刷新」（60 秒冷却） |
| `connect` / `charing` / `wait_charing` | 插枪时立即读 1 次，之后每 `BYD_POLL_INTERVAL_SECONDS`（默认 300 秒）读一次。离目标电量不到 2% 时缩短到 60 秒 |

- **读取方式**：未插枪时用 `get_charging_status()`，读的是云端缓存，**不唤醒车辆**。插枪后用 `get_vehicle_realtime()`，能拿到最新电量和续航（车辆充电时本来就醒着）。两者可分别用 `BYD_IDLE_FETCH` / `BYD_ACTIVE_FETCH` 调整。
- **MQTT 推送**：车辆主动推送的数据也会被采用，不额外发请求。
- **出错处理**：登录失效、超时、限流等错误都在车辆模块内部处理。连续出错时轮询间隔会成倍拉长，限流时至少等 15 分钟。**这些错误不会影响充电桩的局域网控制和 WebSocket 推送。**

### 4. 目标电量自动停充
- 可选：关闭 / 80% / 90% / 100%。设置保存在 `DATA_DIR/vehicle.json`（Docker 中是命名卷 `charger-data`），重启不丢失。
- **触发条件**：充电桩处于 `charing`，并且读到的车辆电量 ≥ 目标时，下发 **DP 124 = `CloseCharging`**。触发原因会记入日志（调试面板 → 日志），并显示在车辆卡片上。
- **只停一次**：同一次充电只下发一次停充指令；如果 2 分钟后仍在充电，才会再发一次。遇到继电器保护间隔，会等间隔过去后自动重试。
- **手动继续充电**：自动停充后，如果你手动重新启动，本次插枪期间不会再自动停充。拔枪或修改目标后恢复。
- **会略微超出目标**：电量是按轮询读到的，可能比目标高约 1%。接近目标时会自动加快轮询来减小误差。

接口：`GET /api/vehicle`、`POST /api/vehicle/refresh`（冷却期内返回 429）、`PUT /api/vehicle/target {"target_soc": 80 | null}`。WebSocket 推送 `vehicle` 事件。

## 架构要点

- **Provider 模式**：`ChargerProvider` 定义 `get_state / start_charging / stop_charging / set_current / set_delay / cancel_delay / set_duration_limit / subscribe`。
  业务规则（防抖、范围校验、预约、状态推导）都在基类里；子类只负责发送原始 DP（`_send_dps`）和上报原始 DP（`_apply_dps`），所以 Mock 和真机的行为完全一致。
- **真机连接稳定性**：一个专用线程串行处理查询、推送和控制指令，同一时间只使用一个 TCP 连接。空闲时主动关闭连接并等待下一次查询。通信出错或长连接超时才会标记离线并按指数退避重连，重连期间控制请求返回 503。
- **状态推导优先级**：故障位图非 0 → DP 101 `value_map` → DP 3 涂鸦标准 `work_state` → 功率大于 0 视为充电中。
- **WebSocket**：新连接先收到一个 `snapshot`（状态、原始 DP、15 分钟功率历史、事件日志、映射表），之后增量推送 `state` / `raw` / `log` / `mapping` 事件。
  客户端发送 `refresh` 请求即时查询充电桩，结果通过原有事件推送。`ping` 只用于浏览器与服务器之间的保活。
  启用令牌验证时，`/ws` 优先使用 `Authorization: Bearer <token>` 请求头，未提供 Bearer 令牌时可使用 `?token=` 查询参数。

### REST API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查（不需要令牌） |
| GET | `/api/config` | 档位、电流范围、延时策略等 |
| GET | `/api/state` | 当前状态 + 原始 dps |
| POST | `/api/charge/start` · `/api/charge/stop` | 启动 / 停止 |
| POST | `/api/charge/current` | `{"amps": 16}` |
| POST / DELETE | `/api/charge/schedule` | `{"delay_minutes": 120}` / 取消 |
| POST | `/api/charge/duration-limit` | `{"hours": 4}`，0 表示不限制 |
| GET / POST | `/api/mapping` · `/api/mapping/reload` | 查看 / 热加载 DP 映射 |
| POST | `/api/mock/{plug,unplug,fault,clear_fault}` | 仅 Mock 模式 |
| WS | `/ws` | 实时推送（支持 Bearer 请求头和 `?token=`） |

## PWA 与安全提示

- 在 `frontend/` 运行 `npm ci && npm run build` 生成 `frontend/dist`，由 FastAPI 提供页面、应用清单和 Service Worker。Docker 镜像会自动执行前端构建。
- 请用设备信任的 **HTTPS** 地址打开应用（本机测试也可用 `http://localhost`）。Android Chrome 可点页面上的「安装应用」，也可从浏览器菜单安装。iOS Safari 用「分享 → 添加到主屏幕」。
- 手机通过 `http://192.168.x.x` 访问时可以使用网页。要启用安装和离线缓存，请在充电服务前配置 HTTPS 反向代理，例如 Caddy、Nginx Proxy Manager 或 Tailscale Serve。
- 这个服务能直接开关 7 kW 的大功率设备，**不要不设 `API_TOKEN` 就暴露到公网**。远程访问建议用 VPN（Tailscale / WireGuard）。
- 后端只能跑**单 worker**（Dockerfile 已固定），否则多个进程会抢设备唯一的 TCP 连接。
