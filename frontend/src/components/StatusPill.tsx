import type { ChargerState } from '../types'
import { STATUS_META, faultName } from '../lib/format'

export function StatusPill({ state }: { state: ChargerState | null }) {
  const status = state?.status ?? 'unknown'
  const meta = STATUS_META[status]
  return (
    <div className="flex flex-col items-center gap-2">
      <div className={`inline-flex items-center gap-2 rounded-full bg-card px-3.5 py-1.5 text-sm font-semibold ring-1 ring-white/[0.05] ${meta.tone}`}>
        <span aria-hidden className={`size-2 rounded-full ${meta.dot} ${status === 'charging' ? 'pulse-ring' : ''}`} />
        <span aria-hidden>{meta.icon}</span>
        {meta.label}
        {state?.current_limit_a != null && <span className="font-medium text-ink-2">· 上限 {state.current_limit_a}A</span>}
      </div>
      {state && (state.faults.length > 0 || state.warnings.length > 0) && (
        <ul className="flex flex-wrap justify-center gap-1.5 text-xs">
          {state.faults.map((f) => (
            <li key={f} className="rounded-full bg-crit/15 px-2.5 py-1 font-semibold text-crit-ink"><span aria-hidden>⚠ </span>{faultName(f)}</li>
          ))}
          {state.warnings.map((w) => (
            <li key={w} className="rounded-full bg-warn/15 px-2.5 py-1 font-semibold text-warn"><span aria-hidden>▲ </span>告警：{faultName(w)}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
