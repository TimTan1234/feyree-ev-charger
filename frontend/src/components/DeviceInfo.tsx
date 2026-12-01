import type { ChargerState } from '../types'
import { fmt } from '../lib/format'
import { Card } from './Card'

const LABELS: Record<string, string> = {
  system_version: '系统版本',
  sw_version: '固件版本',
  hw_version: '硬件版本',
  balance_energy: '剩余可用电流',
  rfid_enabled: '刷卡模式',
  work_mode: '工作模式',
  max_set_a: '最大电流档',
  phase_flag: '相位',
  'last_session_log.start_time': '上次开始',
  'last_session_log.duration': '上次时长',
  'last_session_log.energy': '上次电量（日志）',
  'last_session_log.mode': '上次方式',
}

function show(key: string, v: unknown): string {
  if (key === 'rfid_enabled') return v ? '需刷卡' : '即插即充'
  if (key === 'balance_energy' && typeof v === 'number') return `${v} A`
  if (key === 'last_session_log.mode' && typeof v === 'string') {
    const id = v.replace(/^ID:/, '')
    return id === 'PLUG' ? '即插即充' : id === 'APP' ? 'App 启动' : `刷卡 ${id}`
  }
  if (v === null || v === undefined || v === '') return '—'
  return String(v)
}

export function DeviceInfo({ state }: { state: ChargerState | null }) {
  const info = state?.device_info ?? {}
  const rows = Object.keys(LABELS).filter((k) => k in info)
  return (
    <Card title="设备信息">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <div><dt className="text-xs text-ink-2">上次电量</dt><dd>{fmt(state?.last_energy_kwh, 2)} kWh</dd></div>
        {state?.total_energy_kwh != null && <div><dt className="text-xs text-ink-2">累计电量</dt><dd>{fmt(state.total_energy_kwh, 1)} kWh</dd></div>}
        {rows.map((k) => (
          <div key={k} className="min-w-0">
            <dt className="text-xs text-ink-2">{LABELS[k]}</dt>
            <dd className="truncate">{show(k, info[k])}</dd>
          </div>
        ))}
      </dl>
    </Card>
  )
}
