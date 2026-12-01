import type { ChargerStatus } from '../types'

export const fmt = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : v.toFixed(digits)

export function fmtDuration(s: number | null | undefined): string {
  if (s === null || s === undefined) return '—'
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = Math.floor(s % 60)
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`
}

export function fmtClock(tsSeconds: number): string {
  return new Date(tsSeconds * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
}

export function fmtCountdown(seconds: number): string {
  if (seconds <= 0) return '即将开始'
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = Math.floor(seconds % 60)
  return h > 0 ? `${h} 小时 ${m} 分` : `${m} 分 ${String(s).padStart(2, '0')} 秒`
}

// Status palette (reserved colors, always paired with an icon + label)
export const STATUS_META: Record<ChargerStatus, { label: string; tone: string; dot: string; icon: string }> = {
  idle:       { label: '空闲',   tone: 'text-ink-2',     dot: 'bg-ink-2',   icon: '○' },
  plugged_in: { label: '已插枪', tone: 'text-series',    dot: 'bg-series',  icon: '🔌' },
  waiting:    { label: '等待充电', tone: 'text-series',  dot: 'bg-series',  icon: '⏳' },
  charging:   { label: '充电中', tone: 'text-good-ink',  dot: 'bg-good',    icon: '⚡' },
  paused:     { label: '已暂停', tone: 'text-warn',      dot: 'bg-warn',    icon: '⏸' },
  finished:   { label: '已完成', tone: 'text-series',    dot: 'bg-series',  icon: '✓' },
  stopped:    { label: '已停止', tone: 'text-ink-2',     dot: 'bg-ink-2',   icon: '⏹' },
  fault:      { label: '故障',   tone: 'text-crit-ink',  dot: 'bg-crit',    icon: '⚠' },
  offline:    { label: '离线',   tone: 'text-ink-2',     dot: 'bg-axis',    icon: '⌁' },
  unknown:    { label: '未知',   tone: 'text-ink-2',     dot: 'bg-axis',    icon: '?' },
}

// fault bitmap bit names (DP 10) -> 中文
export const FAULT_NAMES: Record<string, string> = {
  err_leak: '漏电故障',
  err_cp: 'CP 信号故障',
  err_temp: '过温保护',
  warn_a_uvp: 'A 相欠压',
  warn_b_uvp: 'B 相欠压',
  warn_c_uvp: 'C 相欠压',
  err_a_ovp: 'A 相过压',
  err_b_ovp: 'B 相过压',
  err_c_ovp: 'C 相过压',
  err_ocp: '过流',
  err_10: '过温',
  err_11: '过温',
  err_esb: '急停',
  warn_pe_sck: '接地检测告警',
  err_leak_sck: '漏电自检故障',
  err_pe: '接地故障',
}
export const faultName = (code: string) => FAULT_NAMES[code] ?? code

export const PERIOD_LABEL: Record<string, string> = { peak: 'Peak', offpeak: 'Off-Peak', flat: '统一电价' }
export const TIER_LABEL: Record<string, string> = { le_1500: '≤1500 kWh/月', gt_1500: '>1500 kWh/月' }

export const fmtMoney = (v: number | null | undefined, currency = 'RM') =>
  v === null || v === undefined ? '—' : `${currency} ${v.toFixed(2)}`

export const fmtHm = (tsSeconds: number) =>
  new Date(tsSeconds * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })

export function fmtAgo(tsSeconds: number | null | undefined, nowSeconds: number): string {
  if (!tsSeconds) return '—'
  const d = Math.max(0, nowSeconds - tsSeconds)
  if (d < 60) return '刚刚'
  if (d < 3600) return `${Math.floor(d / 60)} 分钟前`
  if (d < 86400) return `${Math.floor(d / 3600)} 小时前`
  return `${Math.floor(d / 86400)} 天前`
}

export function fmtMinutes(min: number | null | undefined): string {
  if (min === null || min === undefined) return '—'
  const h = Math.floor(min / 60)
  const m = Math.round(min % 60)
  return h ? `${h} 小时 ${m} 分` : `${m} 分钟`
}
