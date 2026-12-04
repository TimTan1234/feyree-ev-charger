import { useEffect, useState } from 'react'
import type { MyTNBBilling } from '../types'
import { api } from '../lib/api'
import { Card } from './Card'

const rm = new Intl.NumberFormat('en-MY', { style: 'currency', currency: 'MYR' })
const syncTime = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
const money = (value: number | null) => value === null ? '—' : rm.format(value)

export function MyTNBBillingCard() {
  const [bill, setBill] = useState<MyTNBBilling>()

  useEffect(() => {
    let disposed = false
    let inFlight = false
    let enabled = true

    async function refresh() {
      if (disposed || inFlight || !enabled || document.hidden) return
      inFlight = true
      try {
        const snapshot = await api.mytnbBilling()
        enabled = snapshot.status !== 'disabled'
        if (!disposed) setBill(snapshot)
      } catch {
        if (!disposed) setBill((previous) =>
          previous?.reading ? { ...previous, status: 'stale' } : previous)
      } finally {
        inFlight = false
      }
    }

    void refresh()
    const timer = window.setInterval(refresh, 30_000)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      disposed = true
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [])

  if (!bill || bill.status === 'disabled') return null
  const reading = bill.reading
  return (
    <Card title="myTNB 全户电费" aside={
      bill.source === 'mock' && <span className="text-xs font-semibold text-warn">模拟数据</span>
    }>
      {reading ? (
        <>
          <p className="text-xs text-ink-2">本账单周期累计</p>
          <p className="tnum mt-1 text-3xl font-extrabold text-ink">{money(reading.current_cost_rm)}</p>
          <dl className="mt-3 grid grid-cols-2 gap-3 border-y border-line py-3">
            <div>
              <dt className="text-xs text-ink-2">累计用电</dt>
              <dd className="tnum mt-1 text-sm font-semibold">{reading.current_usage_kwh === null ? '—' : `${reading.current_usage_kwh.toFixed(1)} kWh`}</dd>
            </div>
            <div>
              <dt className="text-xs text-ink-2">预计本期账单</dt>
              <dd className="tnum mt-1 text-sm font-semibold">{money(reading.projected_cost_rm)}</dd>
            </div>
          </dl>
          <div className="mt-3 space-y-1 text-xs text-ink-2">
            {reading.cycle_start_date && <p>账单周期从 <time dateTime={reading.cycle_start_date}>{reading.cycle_start_date}</time> 开始</p>}
            <p>最近同步 <time dateTime={reading.fetched_at}>{syncTime.format(new Date(reading.fetched_at))}</time></p>
            {bill.status === 'stale' && <p className="text-warn">暂时无法更新，当前显示上次同步的数据。</p>}
          </div>
        </>
      ) : (
        <p className="text-sm text-ink-2">
          {bill.status === 'loading' ? '正在同步账单。' :
            bill.status === 'configuration_required' ? '请在服务端配置 myTNB 账号和 API 令牌。' :
              '暂时无法同步账单，将自动重试。'}
        </p>
      )}
    </Card>
  )
}
