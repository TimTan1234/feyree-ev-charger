export type ChargerStatus =
  | 'idle'
  | 'plugged_in'
  | 'waiting'
  | 'charging'
  | 'paused'
  | 'finished'
  | 'stopped'
  | 'fault'
  | 'offline'
  | 'unknown'

export interface ScheduleInfo {
  active: boolean
  start_at: number | null
  source: 'device' | 'software' | null
}

export type TariffPeriod = 'peak' | 'offpeak' | 'flat'

export interface MyTNBBilling {
  source: 'mytnb' | 'mock'
  status: 'disabled' | 'configuration_required' | 'loading' | 'ready' | 'stale' | 'unavailable'
  reading: {
    currency: 'MYR'
    current_cost_rm: number | null
    current_usage_kwh: number | null
    projected_cost_rm: number | null
    cycle_start_date: string | null
    fetched_at: string
  } | null
}

export interface DailyCharge {
  date: string
  kwh: number | null
  cost: number | null
  currency: string
}

export interface CostInfo {
  enabled: boolean
  currency: string
  mode: 'tou' | 'flat'
  tier: string
  period: TariffPeriod
  rate_sen: number
  energy_rate_sen: number
  next_change_at: number | null
  next_period: TariffPeriod | null
  daily?: DailyCharge[]
  session: {
    by_period: Partial<Record<TariffPeriod, { kwh: number; rate_sen: number; cost: number }>>
    kwh: number
    cost: number
    estimated: boolean
  }
}

export interface TariffInfo {
  enabled: boolean
  currency: string
  timezone: string
  mode: 'tou' | 'flat'
  tier: string
  peak_start: string
  peak_end: string
  peak_weekdays: number[]
  energy_rate_sen: Partial<Record<TariffPeriod, number>>
  total_rate_sen: Partial<Record<TariffPeriod, number>>
  additional_sen_per_kwh: Record<string, number>
  afa_month: string
  afa_sen: number
  tax_percent: number
}

export interface ChargerState {
  status: ChargerStatus
  device_state_raw: string | null
  work_state_raw: string | null
  fault_code: number
  faults: string[]
  warnings: string[]
  connected: boolean
  power_kw: number | null
  voltage_v: number | null
  current_a: number | null
  temperature_c: number | null
  session_energy_kwh: number | null
  last_energy_kwh: number | null
  total_energy_kwh: number | null
  charge_duration_s: number | null
  current_limit_a: number | null
  device_info: Record<string, unknown>
  schedule: ScheduleInfo
  updated_at: number
  cost?: CostInfo
}

export interface RawSnapshot {
  dps: Record<string, unknown>
  changed: Record<string, unknown>
  ts: number
}

export interface DpFieldInfo {
  key: string
  dp_id: string | null
  code: string
  type: string
  access: string
  scale: number
  unit: string | null
  verified: boolean
  description: string
  value_map: Record<string, string>
  commands: Record<string, string>
  labels: string[]
}

export interface MappingInfo {
  source: string | null
  device_profile: Record<string, unknown>
  fields: DpFieldInfo[]
}

export interface LogEvent {
  ts: number
  level: 'info' | 'warning' | 'error' | 'tx' | 'rx'
  message: string
}

export interface AppConfig {
  mock_mode: boolean
  provider: string
  current_presets: number[]
  min_current: number
  max_current: number
  debounce_seconds: number
  delay_strategy: 'software' | 'device' | 'auto'
  device_delay: { key: string; unit: string | null; max: number | null; verified: boolean } | null
  duration_limit: { unit: string | null; max: number | null; verified: boolean } | null
  tariff: TariffInfo
  vehicle: { enabled: boolean; name: string }
  device_profile: Record<string, unknown>
}

export interface VehicleReading {
  soc: number | null
  range_km: number | null
  charging: 'charging' | 'waiting' | 'connected' | 'not_charging' | 'unknown'
  plugged: boolean | null
  time_to_full_min: number | null
  charge_power_kw: number | null
  data_time: number | null
  source: string
  fetched_at: number
}

export interface VehicleSnapshot {
  enabled: true
  provider: string
  name: string
  info: { vin?: string; model?: string; alias?: string }
  reading: VehicleReading | null
  error: { message: string; kind: string; at: number } | null
  fetching: boolean
  polling: { mode: 'idle' | 'active'; interval_s: number | null; next_poll_at: number | null }
  refresh_available_at: number
  refresh_cooldown_s: number
  target_soc: number | null
  target_choices: number[]
  minutes_to_target: number | null
  auto_stop: { at: number; soc: number; target: number; reason: string } | null
  override: boolean
  follow_charger: boolean
  battery_kwh: number
  server_time: number
}

export interface ChargeTimerSnapshot {
  active: boolean
  target_s: number | null
  elapsed_s: number
  remaining_s: number | null
  counting: boolean
  ends_at: number | null
  armed_at: number | null
  result: { at: number; target_s: number; reason: string } | null
}

export type ServerMessage =
  | {
      type: 'snapshot'
      data: {
        state: ChargerState
        raw: RawSnapshot
        history: [number, number][]
        events: LogEvent[]
        mapping: MappingInfo
        vehicle: VehicleSnapshot | null
        timer: ChargeTimerSnapshot | null
      }
    }
  | { type: 'state'; data: ChargerState }
  | { type: 'raw'; data: RawSnapshot }
  | { type: 'log'; data: LogEvent }
  | { type: 'mapping'; data: MappingInfo }
  | { type: 'vehicle'; data: VehicleSnapshot }
  | { type: 'timer'; data: ChargeTimerSnapshot }
  | { type: 'pong' }
