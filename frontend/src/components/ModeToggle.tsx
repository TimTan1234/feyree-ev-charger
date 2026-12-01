import { useEffect, useState } from 'react'
import { ChevronDown, Gauge, Leaf, Zap } from 'lucide-react'
import type { AppConfig, ChargerState } from '../types'
import { api, ApiError } from '../lib/api'
import { useToast } from '../lib/toast'

/** Eco / Standard / Fast current modes (pill segmented control) + all presets in a disclosure. */
export function ModeToggle({ state, config, online }: { state: ChargerState | null; config: AppConfig | null; online: boolean }) {
  const toast = useToast()
  const [pending, setPending] = useState<number | null>(null)
  const presets = config?.current_presets ?? []
  const disabled = !online || !state?.connected

  const modes = presets.length
    ? [
        { id: 'eco', label: '经济', icon: Leaf, amps: presets[0] },
        { id: 'std', label: '标准', icon: Gauge, amps: presets.includes(16) ? 16 : presets[Math.floor(presets.length / 2)] },
        { id: 'fast', label: '快充', icon: Zap, amps: presets[presets.length - 1] },
      ].filter((m, i, arr) => arr.findIndex((x) => x.amps === m.amps) === i)
    : []
  const reported = state?.current_limit_a ?? null
  const active = pending ?? reported

  // Keep showing the requested value until the charger itself reports it, so the
  // highlight doesn't bounce back to the old mode while the device is still applying.
  useEffect(() => {
    if (pending != null && reported === pending) setPending(null)
  }, [pending, reported])
  // Safety net: if the device never confirms, fall back to the real value.
  useEffect(() => {
    if (pending == null) return
    const t = setTimeout(() => setPending(null), 10_000)
    return () => clearTimeout(t)
  }, [pending])

  const set = async (amps: number) => {
    if (amps === reported) return
    setPending(amps)
    try {
      await api.setCurrent(amps)
      toast(`电流已设为 ${amps} A`, 'success')
    } catch (e) {
      setPending(null)
      toast(e instanceof ApiError ? e.message : '设置失败', 'error')
    }
  }

  return (
    <fieldset disabled={disabled} className="mx-auto w-full max-w-sm">
      <legend className="sr-only">充电电流模式</legend>
      <div className="flex rounded-full bg-card p-1 ring-1 ring-white/[0.05]">
        {modes.map(({ id, label, icon: Icon, amps }) => (
          <label key={id} className="relative flex-1 cursor-pointer has-[:disabled]:cursor-not-allowed">
            <input type="radio" name="mode" value={amps} checked={active === amps} onChange={() => set(amps)} className="peer sr-only" />
            <span className="flex h-10 items-center justify-center gap-1.5 rounded-full text-sm font-semibold text-ink-2 transition peer-checked:bg-accent peer-checked:text-accent-ink peer-checked:glow peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent peer-disabled:opacity-40">
              <Icon className="size-4" strokeWidth={2.4} aria-hidden />
              {label}
              <span className="text-[11px] font-medium opacity-70">{amps}A</span>
            </span>
          </label>
        ))}
      </div>

      <details className="group mt-2">
        <summary className="mx-auto flex w-fit cursor-pointer list-none items-center gap-1 rounded-full px-3 py-1 text-xs text-ink-2 hover:text-ink [&::-webkit-details-marker]:hidden">
          全部档位{active != null && <span className="text-ink">（当前 {active}A）</span>}
          <ChevronDown className="size-3.5 transition group-open:rotate-180" aria-hidden />
        </summary>
        <div className="mt-2 grid grid-cols-4 gap-2 sm:grid-cols-7">
          {presets.map((a) => (
            <label key={a} className="cursor-pointer has-[:disabled]:cursor-not-allowed">
              <input type="radio" name="amps" value={a} checked={active === a} onChange={() => set(a)} className="peer sr-only" />
              <span className="flex h-11 items-center justify-center rounded-2xl bg-card text-sm font-semibold text-ink-2 ring-1 ring-white/[0.05] transition peer-checked:bg-accent peer-checked:text-accent-ink peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent peer-disabled:opacity-40">
                {a}A{pending === a && '…'}
              </span>
            </label>
          ))}
        </div>
      </details>
    </fieldset>
  )
}
