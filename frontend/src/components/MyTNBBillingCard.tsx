import { useEffect, useState } from 'react'
import type { MyTNBBilling } from '../types'
import { api, ApiError } from '../lib/api'
import { Card } from './Card'

const rm = new Intl.NumberFormat('en-MY', { style: 'currency', currency: 'MYR' })
const syncTime = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
const money = (value: number | null) => value === null ? '—' : rm.format(value)

const statusMessage = {
  loading: '正在读取账单状态。',
  disabled: '云端账单未启用。请在服务端 .env 设置 MYTNB_ENABLED=true 后重建容器。',
  configuration_required: '请检查服务端的 myTNB 邮箱、密码、合约账号和 API_TOKEN。',
  unavailable: '暂时无法同步 myTNB，请检查服务端日志。系统会自动重试。',
  unsupported: '当前后端未提供 myTNB 接口，请拉取新版并重建容器。',
  unauthorized: '账单接口未授权，请检查充电桩的 API_TOKEN。',
  unreachable: '无法读取账单状态，系统会自动重试。',
}

type BillingView = MyTNBBilling | {
  status: 'loading' | 'unsupported' | 'unauthorized' | 'unreachable'
  source?: never
  reading?: never
}

export function MyTNBBillingCard() {
  const [bill, setBill] = useState<BillingView>({ status: 'loading' })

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
        if (!disposed) setBill(snapshot.status ? snapshot : { status: 'unsupported' })
      } catch (error) {
        if (disposed) return
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
          setBill({ status: 'unauthorized' })
        } else if (error instanceof ApiError && error.status === 404) {
          setBill({ status: 'unsupported' })
        } else {
          setBill((previous) => previous.reading ? { ...previous, status: 'stale' } : { status: 'unreachable' })
        }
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
        <p role="status" className="text-sm text-ink-2">
          {bill.status === 'ready' || bill.status === 'stale' ? statusMessage.unavailable : statusMessage[bill.status]}
        </p>
      )}
    </Card>
  )
}
