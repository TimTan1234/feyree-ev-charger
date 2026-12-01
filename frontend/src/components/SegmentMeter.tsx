import { Zap } from 'lucide-react'
import type { ChargerState, VehicleSnapshot } from '../types'
import { STATUS_META, fmtDuration, fmtMinutes } from '../lib/format'

const SEGMENTS = 6

/**
 * Six-segment meter.
 * - With a vehicle SoC (BYD): segments = car battery %, plus a target marker.
 * - Without: charger load (power ÷ max power at the current limit), since an AC wallbox can't read SoC.
 */
export function SegmentMeter({ state, vehicle }: { state: ChargerState | null; vehicle?: VehicleSnapshot | null }) {
  const charging = state?.status === 'charging'
  const soc = vehicle?.reading?.soc ?? null
  const socMode = soc !== null
  const meta = STATUS_META[state?.status ?? 'unknown']

  const maxKw = state?.voltage_v && state?.current_limit_a ? (state.voltage_v * state.current_limit_a) / 1000 : null
  const load = charging && maxKw && state?.power_kw != null ? Math.min(1, state.power_kw / maxKw) : 0
  const frac = socMode ? soc / 100 : load
  const pct = Math.round(frac * 100)
  const filled = socMode ? Math.round(frac * SEGMENTS) : charging ? Math.max(1, Math.round(load * SEGMENTS)) : 0
  const target = vehicle?.target_soc ?? null
  const targetSeg = socMode && target ? Math.ceil((target / 100) * SEGMENTS) - 1 : -1
  const eta = vehicle?.minutes_to_target ?? null

  const label = socMode ? '车辆电量' : '充电负载'
  return (
    <section aria-label={label} className="flex items-center gap-4 rounded-3xl bg-card p-4 ring-1 ring-white/[0.04]">
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-valuetext={socMode ? `${pct}%${target ? `，目标 ${target}%` : ''}` : charging ? `${pct}%` : meta.label}
        className="flex h-24 flex-1 gap-1.5"
      >
        {Array.from({ length: SEGMENTS }, (_, i) => {
          const on = i < filled
          const head = charging && i === Math.min(filled, SEGMENTS - 1) && filled < SEGMENTS
          return (
            <div key={i} className={`relative flex-1 rounded-lg ${on ? 'bg-accent glow' : 'bg-accent-dim/70'} ${head ? 'seg-breathe' : ''} ${i === targetSeg ? 'ring-2 ring-ink/70 ring-offset-2 ring-offset-card' : ''}`}>
              {head && <Zap className="absolute inset-0 m-auto size-4 text-accent" strokeWidth={2.5} />}
            </div>
          )
        })}
      </div>
      <div className="w-28 shrink-0 text-right">
        <div className={`text-4xl font-extrabold tracking-tight ${socMode || charging ? 'text-ink' : 'text-ink-2'} ${charging ? 'glow-text' : ''}`}>
          {socMode || charging ? `${pct}%` : '—'}
        </div>
        {socMode ? (
          <>
            <div className="mt-1 text-sm font-semibold text-ink">
              {charging && eta != null ? fmtMinutes(eta) : charging ? fmtDuration(state?.charge_duration_s) : target ? `目标 ${target}%` : meta.label}
            </div>
            <div className="text-[11px] text-ink-2">{charging && eta != null ? `到 ${target ?? 100}%` : charging ? '已充时长' : '车辆电量'}</div>
          </>
        ) : (
          <>
            <div className="tnum mt-1 text-sm font-semibold text-ink">{fmtDuration(state?.charge_duration_s)}</div>
            <div className="text-[11px] text-ink-2">{charging ? '负载 · 已充时长' : meta.label}</div>
          </>
        )}
      </div>
    </section>
  )
}
