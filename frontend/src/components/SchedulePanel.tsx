import { useEffect, useState } from 'react'
import type { AppConfig, ChargerState } from '../types'
import { api, ApiError } from '../lib/api'
import { fmtCountdown } from '../lib/format'
import { useToast } from '../lib/toast'
import { Card } from './Card'

const QUICK_HOURS = [1, 2, 4, 6]

function minutesUntil(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number)
  const now = new Date()
  const target = new Date(now)
  target.setHours(h, m, 0, 0)
  if (target <= now) target.setDate(target.getDate() + 1)
  return Math.max(1, Math.round((target.getTime() - now.getTime()) / 60000))
}

export function SchedulePanel({ state, config, online }: { state: ChargerState | null; config: AppConfig | null; online: boolean }) {
  const toast = useToast()
  const [time, setTime] = useState(() => `${String((new Date().getHours() + 1) % 24).padStart(2, '0')}:00`)
  const [now, setNow] = useState(() => Date.now() / 1000)
  const schedule = state?.schedule
  const disabled = !online || !state?.connected

  useEffect(() => {
    if (!schedule?.active) return
    const t = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(t)
  }, [schedule?.active])

  const call = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn()
      toast(ok, 'success')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '请求失败', 'error')
    }
  }


  return (
    <Card
      title="预约 / 定时"
      aside={config && <span className="text-xs text-ink-2">延时方式：{config.delay_strategy === 'software' ? '后端定时器' : config.delay_strategy === 'device' ? '设备 DP' : '自动'}</span>}
    >
      {schedule?.active && schedule.start_at ? (
        <div className="flex items-center justify-between gap-3 rounded-2xl bg-card-2 p-3.5 ring-1 ring-accent/30">
          <div>
            <div className="text-xs text-ink-2">
              将于 {new Date(schedule.start_at * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })} 开始（{schedule.source === 'device' ? '设备端' : '后端定时'}）
            </div>
            <div className="tnum mt-0.5 text-lg font-semibold">{fmtCountdown(schedule.start_at - now)}</div>
          </div>
          <button type="button" onClick={() => call(api.cancelSchedule, '已取消预约')} className="h-10 rounded-lg border border-line px-4 text-sm text-ink hover:bg-line/40">
            取消
          </button>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-4 gap-2">
            {QUICK_HOURS.map((h) => (
              <button
                key={h}
                type="button"
                disabled={disabled}
                onClick={() => call(() => api.schedule(h * 60), `已预约 ${h} 小时后开始充电`)}
                className="h-12 rounded-2xl bg-card-2 text-sm font-semibold text-ink ring-1 ring-white/[0.06] hover:ring-accent disabled:opacity-40"
              >
                {h} 小时后
              </button>
            ))}
          </div>
          <form
            className="mt-2 flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              const mins = minutesUntil(time)
              call(() => api.schedule(mins), `已预约 ${time} 开始充电`)
            }}
          >
            <label className="flex min-w-0 flex-1 items-center gap-2 rounded-2xl bg-card-2 px-3 ring-1 ring-white/[0.06]">
              <span className="shrink-0 text-sm text-ink-2">开始时间</span>
              <input type="time" name="start_time" required value={time} onChange={(e) => setTime(e.target.value)} className="tnum h-11 w-full min-w-0 bg-transparent text-ink outline-none" />
            </label>
            <button type="submit" disabled={disabled} className="h-12 shrink-0 rounded-2xl bg-accent px-5 text-sm font-bold text-accent-ink disabled:opacity-40">
              预约
            </button>
          </form>
        </>
      )}

    </Card>
  )
}
