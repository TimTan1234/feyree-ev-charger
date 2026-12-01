import { BatteryCharging, Zap } from 'lucide-react'
import type { AppConfig, ChargeTimerSnapshot, ChargerState, VehicleSnapshot } from '../types'
import { fmt } from '../lib/format'
import { StatCard } from '../components/Card'
import { ChargeTimerCard } from '../components/ChargeTimerCard'
import { HeroCar } from '../components/HeroCar'
import { ModeToggle } from '../components/ModeToggle'
import { SegmentMeter } from '../components/SegmentMeter'
import { SessionSheet } from '../components/SessionSheet'
import { StatusPill } from '../components/StatusPill'
import { VehicleCard } from '../components/VehicleCard'

export function ChargeView({ state, config, online, vehicle, timer }: { state: ChargerState | null; config: AppConfig | null; online: boolean; vehicle: VehicleSnapshot | null; timer: ChargeTimerSnapshot | null }) {
  const charging = state?.status === 'charging'
  const model = String(config?.device_profile?.model ?? 'EV Charger').replace(/^feyree-/i, 'Feyree ')
  return (
    <div className="space-y-4">
      <div className="text-center">
        <h1 className="text-3xl font-extrabold tracking-tight">{model}</h1>
        <div className="mt-3"><StatusPill state={state} /></div>
      </div>
      <ModeToggle state={state} config={config} online={online} />
      <HeroCar status={state?.status ?? 'unknown'} />
      <SegmentMeter state={state} vehicle={vehicle} />
      <div className="grid grid-cols-2 gap-3">
        <StatCard icon={<Zap className="size-5" strokeWidth={2.4} />} tone={charging ? 'accent' : 'muted'} label="充电功率" value={fmt(state?.power_kw, 2)} unit="kW" />
        <StatCard icon={<BatteryCharging className="size-5" strokeWidth={2.4} />} tone={charging ? 'accent' : 'muted'} label="本次电量" value={fmt(state?.session_energy_kwh, 2)} unit="kWh" />
      </div>
      {config?.vehicle.enabled && vehicle && <VehicleCard vehicle={vehicle} charger={state} />}
      <ChargeTimerCard timer={timer} charger={state} online={online} />
      <SessionSheet state={state} config={config} online={online} />
    </div>
  )
}
