import { useEffect, useState } from 'react'
import { CircleCheck, Timer } from 'lucide-react'
import type { ChargeTimerSnapshot, ChargerState } from '../types'
import { api, ApiError } from '../lib/api'
import { fmtHm, fmtMinutes } from '../lib/format'
import { useToast } from '../lib/toast'
import { IconBadge } from './Card'

const PRESETS = [60, 120, 180, 240] // minutes

/** "Charge for N hours, then stop" — counts charging time only (backend timer, DP 124 CloseCharging). */
export function ChargeTimerCard({ timer, charger, online }: { timer: ChargeTimerSnapshot | null; charger: ChargerState | null; online: boolean }) {
  const toast = useToast()
  const [custom, setCustom] = useState('')
  const [now, setNow] = useState(() => Date.now() / 1000)
  const active = !!timer?.active
  const counting = !!timer?.counting
  const target = timer?.target_s ?? null
  const disabled = !online || !charger?.connected

  // smooth local countdown between server updates (server publishes every ~10 s)
  useEffect(() => {
    if (!counting) return
    const t = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(t)
  }, [counting])
  const remaining = timer?.ends_at ? Math.max(0, timer.ends_at - now) : timer?.remaining_s ?? null
  const progress = target && remaining != null ? Math.min(1, 1 - remaining / target) : 0
  const recentResult = !active && timer?.result && now - timer.result.at < 12 * 3600 ? timer.result : null

  const set = async (minutes: number | null) => {
    try {
      await api.setTimer(minutes)
      toast(minutes ? `充满 ${fmtMinutes(minutes)}后自动停止` : '已取消定时停充', 'success')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '设置失败', 'error')
    }
  }

  const fmtRemain = (s: number) => {
    const h = Math.floor(s / 3600)
    const m = Math.floor((s % 3600) / 60)
    const sec = Math.floor(s % 60)
    return `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`
  }

  return (
    <section aria-label="定时停充" className="rounded-3xl bg-card p-4 ring-1 ring-white/[0.04]">
      <header className="flex items-center gap-3">
        <IconBadge tone={counting ? 'accent' : 'muted'}>
          <Timer className="size-5" strokeWidth={2.3} />
        </IconBadge>
        <div className="min-w-0 flex-1">
          <h2 className="font-bold">定时停充</h2>
          <p className="text-xs text-ink-2">只计算实际充电的时间，到时自动停止</p>
        </div>
        {active && (
          <button type="button" onClick={() => set(null)} className="h-9 rounded-full bg-card-2 px-3.5 text-xs font-semibold ring-1 ring-white/[0.06] hover:bg-card-3">
            取消
          </button>
        )}
      </header>

      {active && target ? (
        <div className="mt-4">
          <div className="flex items-end justify-between">
            <div>
              <div className="text-xs text-ink-2">{counting ? '剩余' : '等待开始充电'}</div>
              <div className="tnum text-3xl font-extrabold tracking-tight">{remaining != null ? fmtRemain(remaining) : '—'}</div>
            </div>
            <div className="text-right text-xs text-ink-2">
              共 {fmtMinutes(target / 60)}
              {counting && timer?.ends_at && <div className="text-sm font-semibold text-ink">约 {fmtHm(timer.ends_at)} 停止</div>}
            </div>
          </div>
          <div role="progressbar" aria-label="定时停充进度" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)} className="mt-3 h-2.5 overflow-hidden rounded-full bg-accent-dim/70">
            <div className={`h-full rounded-full bg-accent transition-[width] duration-1000 ${counting ? 'glow' : ''}`} style={{ width: `${progress * 100}%` }} />
          </div>
          {!counting && <p className="mt-2 text-xs text-ink-2">暂停或等待时不计时；拔枪会取消。</p>}
        </div>
      ) : (
        <>
          {recentResult && (
            <p role="status" className="mt-3 flex items-start gap-1.5 rounded-xl bg-accent/10 px-3 py-2 text-xs text-accent">
              <CircleCheck className="mt-px size-3.5 shrink-0" aria-hidden />
              {fmtHm(recentResult.at)} 已自动停止：{recentResult.reason}
            </p>
          )}
          <div className="mt-3 grid grid-cols-4 gap-2">
            {PRESETS.map((m) => (
              <button
                key={m}
                type="button"
                disabled={disabled}
                onClick={() => set(m)}
                className="h-11 rounded-2xl bg-card-2 text-sm font-semibold ring-1 ring-white/[0.06] hover:ring-accent disabled:opacity-40"
              >
                {m / 60} 小时
              </button>
            ))}
          </div>
          <form
            className="mt-2 flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              const h = Number(custom)
              if (h > 0) set(Math.round(h * 60))
            }}
          >
            <label className="flex min-w-0 flex-1 items-center gap-2 rounded-2xl bg-card-2 px-3 ring-1 ring-white/[0.06]">
              <span className="shrink-0 text-sm text-ink-2">充</span>
              <input
                type="number"
                name="timer_hours"
                inputMode="decimal"
                min={0.25}
                max={24}
                step={0.25}
                required
                value={custom}
                onChange={(e) => setCustom(e.target.value)}
                placeholder="例如 1.5"
                className="tnum h-11 w-full min-w-0 bg-transparent text-ink outline-none"
              />
              <span className="shrink-0 text-sm text-ink-2">小时后停止</span>
            </label>
            <button type="submit" disabled={disabled} className="h-11 shrink-0 rounded-2xl bg-accent px-5 text-sm font-bold text-accent-ink disabled:opacity-40">
              设定
            </button>
          </form>
        </>
      )}
    </section>
  )
}
