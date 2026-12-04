import type { AppConfig, ChargerState } from '../types'
import { SchedulePanel } from '../components/SchedulePanel'
import { TariffCard } from '../components/TariffCard'
import { MyTNBBillingCard } from '../components/MyTNBBillingCard'

export function ScheduleView({ state, config, online }: { state: ChargerState | null; config: AppConfig | null; online: boolean }) {
  return (
    <div className="space-y-4">
      <h1 className="text-center text-2xl font-extrabold tracking-tight">预约 / 电价</h1>
      <MyTNBBillingCard />
      <TariffCard state={state} config={config} online={online} />
      <SchedulePanel state={state} config={config} online={online} />
    </div>
  )
}
