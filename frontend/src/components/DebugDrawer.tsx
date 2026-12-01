import { useEffect, useMemo, useState, type RefObject } from 'react'
import type { AppConfig, DpFieldInfo, LogEvent, MappingInfo, RawSnapshot } from '../types'
import { api, ApiError } from '../lib/api'
import { faultName, fmtClock } from '../lib/format'
import { useToast } from '../lib/toast'

type View = 'table' | 'json' | 'log' | 'mock'

interface Props {
  raw: RawSnapshot
  mapping: MappingInfo | null
  events: LogEvent[]
  changedAt: Record<string, number>
  config: AppConfig | null
  dialogRef: RefObject<HTMLDialogElement | null>
}

function decodeValue(f: DpFieldInfo | undefined, v: unknown): string {
  if (!f || v === undefined) return ''
  if (f.type === 'bitmap' && typeof v === 'number') {
    if (!v) return '无'
    const names = Array.from({ length: 32 }, (_, i) => i).filter((i) => (v >> i) & 1).map((i) => faultName(f.labels?.[i] ?? `bit${i}`))
    return names.join('、')
  }
  if (f.type === 'value' && typeof v === 'number' && f.scale && f.scale !== 1) return `${+(v / f.scale).toFixed(3)} ${f.unit ?? ''}`
  if (f.type === 'enum' && typeof v === 'string' && f.value_map && Object.keys(f.value_map).length) return f.value_map[v] ? `→ ${f.value_map[v]}` : '⚠ 未知枚举'
  if (f.unit && typeof v === 'number') return `${v} ${f.unit}`
  return ''
}

const byDp = (a: string, b: string) => (Number(a) || 0) - (Number(b) || 0)

export function DebugDrawer({ raw, mapping, events, changedAt, config, dialogRef: ref }: Props) {
  const toast = useToast()
  const [view, setView] = useState<View>('table')
  const [showRx, setShowRx] = useState(false)
  const [now, setNow] = useState(() => Date.now())

  // light-dismiss fallback where <dialog closedby> is unsupported (Safari / iOS)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog || 'closedBy' in HTMLDialogElement.prototype) return
    const outside = (e: PointerEvent) => {
      const r = dialog.getBoundingClientRect()
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
    }
    let pressedOutside = false
    const down = (e: PointerEvent) => { pressedOutside = outside(e) }
    const up = (e: PointerEvent) => { if (pressedOutside && outside(e)) dialog.close() }
    dialog.addEventListener('pointerdown', down)
    dialog.addEventListener('pointerup', up)
    return () => {
      dialog.removeEventListener('pointerdown', down)
      dialog.removeEventListener('pointerup', up)
    }
  }, [ref])

  // re-render once a second so "changed recently" highlights fade
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [])

  const fieldsByDp = useMemo(() => {
    const m = new Map<string, DpFieldInfo>()
    mapping?.fields.forEach((f) => f.dp_id && m.set(f.dp_id, f))
    return m
  }, [mapping])

  const dpIds = useMemo(
    () => Array.from(new Set([...Object.keys(raw.dps), ...fieldsByDp.keys()])).sort(byDp),
    [raw.dps, fieldsByDp],
  )
  const unmappedFields = mapping?.fields.filter((f) => !f.dp_id) ?? []
  const json = JSON.stringify(Object.fromEntries(Object.entries(raw.dps).sort(([a], [b]) => byDp(a, b))), null, 2)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(json)
      toast('已复制 dps JSON', 'success')
    } catch {
      toast('浏览器不允许复制（非 HTTPS），请长按手动选择', 'error')
    }
  }
  const reload = async () => {
    try {
      const r = await api.reload()
      toast(`已重新加载 DP 映射（${r.mapping.fields.length} 项）和电价配置`, 'success')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '重新加载失败', 'error')
    }
  }
  const mock = async (a: 'plug' | 'unplug' | 'fault' | 'clear_fault') => {
    try {
      await api.mock(a)
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '失败', 'error')
    }
  }

  const visibleEvents = events.filter((e) => showRx || e.level !== 'rx').slice().reverse()
  const views: [View, string][] = [['table', 'DP 表'], ['json', '原始 JSON'], ['log', '日志']]
  if (config?.mock_mode) views.push(['mock', 'Mock'])

  return (
    <>
      <dialog
        ref={ref}
        {...({ closedby: 'any' } as Record<string, string>)}
        aria-labelledby="dp-debug-title"
        className="sheet m-0 mt-auto h-[85dvh] max-h-none w-full max-w-none rounded-t-4xl border border-line bg-card p-0 text-ink sm:ml-auto sm:mt-0 sm:h-dvh sm:max-w-xl sm:rounded-none sm:rounded-l-2xl"
      >
        <div className="flex h-full flex-col">
          <header className="flex items-center gap-2 border-b border-line px-4 py-3">
            <h1 id="dp-debug-title" className="text-base font-semibold">DP 调试面板</h1>
            <span className="text-xs text-ink-2">{raw.ts ? `更新于 ${fmtClock(raw.ts)}` : '尚无数据'}</span>
            <button type="button" onClick={() => ref.current?.close()} className="ml-auto grid size-9 place-items-center rounded-lg text-xl text-ink-2 hover:bg-line/50" aria-label="关闭">
              ×
            </button>
          </header>

          <div className="flex items-center gap-2 px-4 pt-3" role="radiogroup" aria-label="视图">
            {views.map(([v, label]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={view === v}
                onClick={() => setView(v)}
                className={`h-9 rounded-lg px-3 text-sm ${view === v ? 'bg-series/20 text-ink ring-1 ring-series' : 'text-ink-2 hover:bg-line/40'}`}
              >
                {label}
              </button>
            ))}
            <button type="button" onClick={reload} className="ml-auto h-9 rounded-lg border border-line px-3 text-xs text-ink-2 hover:text-ink" title="修改 config/dp_mapping.yaml 或 config/tariff.yaml 后点此热加载">
              ↻ 重载配置
            </button>
          </div>

          <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
            {view === 'table' && (
              <>
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-card text-xs text-ink-2">
                    <tr className="border-b border-line">
                      <th className="py-2 pr-2 font-normal">DP</th>
                      <th className="py-2 pr-2 font-normal">字段</th>
                      <th className="py-2 pr-2 font-normal">原始值</th>
                      <th className="py-2 font-normal">解析</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dpIds.map((dp) => {
                      const f = fieldsByDp.get(dp)
                      const v = raw.dps[dp]
                      const recent = now - (changedAt[dp] ?? 0) < 1600
                      return (
                        <tr key={`${dp}-${changedAt[dp] ?? 0}`} className={`border-b border-line/50 align-top ${recent ? 'flash' : ''}`}>
                          <td className="tnum py-1.5 pr-2 font-mono text-series">{dp}</td>
                          <td className="py-1.5 pr-2">
                            {f ? (
                              <>
                                <div className="flex items-center gap-1">
                                  <span>{f.key}</span>
                                  {f.verified ? <span className="text-good-ink" title="已核对">✓</span> : <span className="text-warn" title="verified: false">⚠</span>}
                                </div>
                                <div className="text-[11px] text-ink-2">{f.code} · {f.type}{f.access === 'rw' ? ' · rw' : ''}</div>
                              </>
                            ) : (
                              <span className="rounded bg-warn/15 px-1.5 py-0.5 text-xs text-warn">未映射</span>
                            )}
                          </td>
                          <td className="break-all py-1.5 pr-2 font-mono text-xs">{v === undefined ? <span className="text-ink-2">（未上报）</span> : JSON.stringify(v)}</td>
                          <td className="py-1.5 text-xs text-ink-2">{decodeValue(f, v)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
                {unmappedFields.length > 0 && (
                  <p className="mt-3 text-xs text-ink-2">
                    尚未配置 dp_id 的字段：{unmappedFields.map((f) => f.key).join('、')}
                  </p>
                )}
                {mapping?.source && <p className="mt-1 text-[11px] text-ink-2">映射文件：{mapping.source}</p>}
              </>
            )}

            {view === 'json' && (
              <div>
                <button type="button" onClick={copy} className="mb-2 h-9 rounded-lg border border-line px-3 text-xs text-ink-2 hover:text-ink">复制 JSON</button>
                <pre className="select-text overflow-auto rounded-lg bg-page p-3 font-mono text-xs leading-relaxed">{json}</pre>
              </div>
            )}

            {view === 'log' && (
              <div>
                <label className="mb-2 flex items-center gap-2 text-xs text-ink-2">
                  <input type="checkbox" name="show_rx" checked={showRx} onChange={(e) => setShowRx(e.target.checked)} /> 显示 RX（设备上报，较多）
                </label>
                <ol className="space-y-1 font-mono text-xs">
                  {visibleEvents.map((e, i) => (
                    <li key={`${e.ts}-${i}`} className="flex gap-2">
                      <span className="tnum shrink-0 text-ink-2">{fmtClock(e.ts)}</span>
                      <span className={`shrink-0 uppercase ${e.level === 'warning' || e.level === 'error' ? 'text-warn' : e.level === 'tx' ? 'text-series' : 'text-ink-2'}`}>{e.level.slice(0, 4)}</span>
                      <span className="break-all">{e.message}</span>
                    </li>
                  ))}
                  {!visibleEvents.length && <li className="text-ink-2">暂无日志</li>}
                </ol>
              </div>
            )}

            {view === 'mock' && (
              <div className="space-y-3 text-sm">
                <p className="text-ink-2">模拟车辆/桩体的物理事件（仅 MOCK_MODE=true）。</p>
                <div className="grid grid-cols-2 gap-2">
                  <button type="button" onClick={() => mock('plug')} className="h-11 rounded-xl border border-line bg-card-2 hover:border-series">🔌 插枪</button>
                  <button type="button" onClick={() => mock('unplug')} className="h-11 rounded-xl border border-line bg-card-2 hover:border-series">⏏ 拔枪</button>
                  <button type="button" onClick={() => mock('fault')} className="h-11 rounded-xl border border-line bg-card-2 hover:border-crit">⚠ 注入故障</button>
                  <button type="button" onClick={() => mock('clear_fault')} className="h-11 rounded-xl border border-line bg-card-2 hover:border-good">✓ 清除故障</button>
                </div>
                <p className="text-xs text-ink-2">提示：设置 MOCK_SPEED=60 可让电量/时长 60 倍速累计。</p>
              </div>
            )}
          </div>
        </div>
      </dialog>
    </>
  )
}
