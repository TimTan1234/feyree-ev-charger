import type { AppConfig, ChargeTimerSnapshot, MappingInfo, MyTNBBilling, ScheduleInfo, VehicleSnapshot } from '../types'

const TOKEN_KEY = 'ev.apiToken'
export const getToken = () => localStorage.getItem(TOKEN_KEY) ?? ''
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t)

export class ApiError extends Error {
  status: number
  retryAfter?: number
  constructor(status: number, message: string, retryAfter?: number) {
    super(message)
    this.status = status
    this.retryAfter = retryAfter
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : res.statusText
    throw new ApiError(res.status, detail, data.retry_after)
  }
  return data as T
}

export const api = {
  config: () => request<AppConfig>('GET', '/config'),
  mytnbBilling: () => request<MyTNBBilling>('GET', '/mytnb/billing'),
  start: () => request<{ result: string }>('POST', '/charge/start'),
  stop: () => request<{ result: string }>('POST', '/charge/stop'),
  setCurrent: (amps: number) => request<{ current_limit_a: number }>('POST', '/charge/current', { amps }),
  schedule: (delay_minutes: number) => request<ScheduleInfo>('POST', '/charge/schedule', { delay_minutes }),
  cancelSchedule: () => request('DELETE', '/charge/schedule'),
  setDurationLimit: (hours: number) => request<{ hours: number }>('POST', '/charge/duration-limit', { hours }),
  reload: () => request<{ mapping: MappingInfo; tariff: unknown }>('POST', '/reload'),
  setTimer: (minutes: number | null) => request<ChargeTimerSnapshot>('PUT', '/charge/timer', { minutes }),
  vehicleRefresh: () => request<VehicleSnapshot>('POST', '/vehicle/refresh'),
  vehicleTarget: (target_soc: number | null) => request<VehicleSnapshot>('PUT', '/vehicle/target', { target_soc }),
  mock: (action: 'plug' | 'unplug' | 'fault' | 'clear_fault') => request('POST', `/mock/${action}`),
}

export function wsUrl(): string {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const token = getToken()
  return `${proto}://${location.host}/ws${token ? `?token=${encodeURIComponent(token)}` : ''}`
}
