import { useEffect, useRef, useState } from 'react'
import { EllipsisVertical, Wifi, WifiOff } from 'lucide-react'
import type { AppConfig } from './types'
import { api, ApiError, getToken, setToken } from './lib/api'
import { useCharger } from './lib/useCharger'
import { ToastProvider } from './lib/toast'
import { BottomNav, VIEWS, type View } from './components/BottomNav'
import { DebugDrawer } from './components/DebugDrawer'
import { InstallApp } from './components/InstallApp'
import { ChargeView } from './views/ChargeView'
import { MonitorView } from './views/MonitorView'
import { ScheduleView } from './views/ScheduleView'
import { DeviceView } from './views/DeviceView'

const viewFromHash = (): View => {
  const h = location.hash.slice(1)
  return (VIEWS.some((v) => v.id === h) ? h : 'charge') as View
}

function TokenGate({ onSave }: { onSave: (t: string) => void }) {
  const [v, setV] = useState('')
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-4 p-6">
      <h1 className="text-2xl font-extrabold">需要访问令牌</h1>
      <p className="text-sm text-ink-2">服务端设置了 API_TOKEN，请输入后继续（保存在本机浏览器）。</p>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); onSave(v.trim()) }}>
        <input autoFocus type="password" name="token" autoComplete="current-password" value={v} onChange={(e) => setV(e.target.value)} className="h-12 flex-1 rounded-2xl bg-card px-4 ring-1 ring-white/[0.08] outline-none focus:ring-accent" aria-label="API Token" />
        <button className="h-12 rounded-2xl bg-accent px-5 font-bold text-accent-ink">确定</button>
      </form>
    </main>
  )
}

function Dashboard() {
  const [token, setTok] = useState(getToken)
  const [config, setConfig] = useState<AppConfig | null>(null)
  const [needToken, setNeedToken] = useState(false)
  const [view, setView] = useState<View>(viewFromHash)
  const debugRef = useRef<HTMLDialogElement>(null)
  const store = useCharger(token)

  useEffect(() => {
    const onHash = () => {
      setView(viewFromHash())
      window.scrollTo({ top: 0 })
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    api.config().then(setConfig).catch((e) => e instanceof ApiError && e.status === 401 && setNeedToken(true))
  }, [token])

  // re-fetch config when the mapping is reloaded (presets / limits may change)
  useEffect(() => {
    if (store.mapping) api.config().then(setConfig).catch(() => {})
  }, [store.mapping])

  if (needToken || store.ws === 'unauthorized') {
    return <TokenGate onSave={(t) => { setToken(t); setTok(t); setNeedToken(false) }} />
  }

  const online = store.ws === 'open'
  const s = store.state
  const linkOk = online && !!s?.connected
  const mappedIds = new Set(store.mapping?.fields.map((f) => f.dp_id).filter(Boolean))
  const unknownCount = Object.keys(store.raw.dps).filter((k) => !mappedIds.has(k)).length
  const openDebug = () => debugRef.current?.showModal()

  return (
    <>
      <header className="mx-auto flex max-w-md items-center justify-between px-4 pt-3">
        <span
          role="img"
          aria-label={linkOk ? '已连接：实时推送正常，设备在线' : online ? '设备离线' : '与服务器的连接已断开'}
          className={`grid size-11 place-items-center rounded-full bg-card ring-1 ring-white/[0.06] ${linkOk ? 'text-accent' : 'text-crit-ink'}`}
        >
          {linkOk ? <Wifi className="size-5" aria-hidden /> : <WifiOff className="size-5" aria-hidden />}
        </span>
        <div className="flex items-center gap-2 text-sm font-semibold">
          家用充电桩
          {config?.mock_mode && <span className="rounded-full bg-warn/15 px-2 py-0.5 text-[10px] font-bold text-warn">MOCK</span>}
        </div>
        <button
          type="button"
          onClick={openDebug}
          aria-haspopup="dialog"
          aria-label={`DP 调试面板${unknownCount ? `（${unknownCount} 个未映射 DP）` : ''}`}
          className="relative grid size-11 place-items-center rounded-full bg-card text-ink ring-1 ring-white/[0.06] hover:bg-card-2"
        >
          <EllipsisVertical className="size-5" aria-hidden />
          {unknownCount > 0 && <span aria-hidden className="absolute -right-0.5 -top-0.5 grid size-4 place-items-center rounded-full bg-warn text-[10px] font-bold text-black">{unknownCount}</span>}
        </button>
      </header>
      <InstallApp />

      <main className="mx-auto max-w-md px-4 pb-32 pt-4">
        {view === 'charge' && <ChargeView state={s} config={config} online={online} vehicle={store.vehicle} timer={store.timer} />}
        {view === 'monitor' && <MonitorView state={s} history={store.history} />}
        {view === 'schedule' && <ScheduleView state={s} config={config} online={online} />}
        {view === 'device' && <DeviceView state={s} config={config} ws={store.ws} onOpenDebug={openDebug} />}
      </main>

      <BottomNav current={view} />
      <DebugDrawer dialogRef={debugRef} raw={store.raw} mapping={store.mapping} events={store.events} changedAt={store.changedAt} config={config} />
    </>
  )
}

export default function App() {
  return (
    <ToastProvider>
      <Dashboard />
    </ToastProvider>
  )
}
