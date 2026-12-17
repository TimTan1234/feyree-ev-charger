import type { AppConfig, ChargerState } from '../types'
import type { WsStatus } from '../lib/useCharger'
import { Card } from '../components/Card'
import { DeviceInfo } from '../components/DeviceInfo'

const WS_LABEL: Record<WsStatus, string> = { connecting: '连接中', open: '实时连接', closed: '重连中', unauthorized: '未授权' }

export function DeviceView({ state, config, ws, onOpenDebug }: { state: ChargerState | null; config: AppConfig | null; ws: WsStatus; onOpenDebug: () => void }) {
  const standby = config?.mock_mode === false && state?.status === 'idle'
  const rows: [string, string, boolean][] = [
    ['服务器推送', WS_LABEL[ws], ws === 'open'],
    ['充电桩连接', !state?.connected ? '离线' : standby ? '待机（短连接）' : '在线', !!state?.connected],
    ['驱动模式', config ? (config.mock_mode ? 'Mock 模拟' : 'TinyTuya 局域网') : '—', true],
  ]
  return (
    <div className="space-y-4">
      <h1 className="text-center text-2xl font-extrabold tracking-tight">设备</h1>
      <Card title="连接">
        <dl className="space-y-2.5 text-sm">
          {rows.map(([k, v, ok]) => (
            <div key={k} className="flex items-center justify-between">
              <dt className="text-ink-2">{k}</dt>
              <dd className="flex items-center gap-2 font-semibold">
                <span aria-hidden className={`size-2 rounded-full ${ok ? 'bg-accent' : 'bg-crit'}`} />
                {v}
              </dd>
            </div>
          ))}
        </dl>
        <button type="button" onClick={onOpenDebug} className="mt-4 h-11 w-full rounded-2xl bg-card-2 text-sm font-semibold ring-1 ring-white/[0.06] hover:bg-card-3">
          打开 DP 调试面板
        </button>
      </Card>
      <DeviceInfo state={state} />
    </div>
  )
}
