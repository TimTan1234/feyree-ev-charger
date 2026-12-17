import { useEffect, useReducer, useRef } from 'react'
import type { ChargeTimerSnapshot, ChargerState, LogEvent, MappingInfo, RawSnapshot, ServerMessage, VehicleSnapshot } from '../types'
import { wsUrl } from './api'

export type WsStatus = 'connecting' | 'open' | 'closed' | 'unauthorized'

export interface ChargerStore {
  ws: WsStatus
  state: ChargerState | null
  raw: RawSnapshot
  history: [number, number][] // [unix s, kW]
  events: LogEvent[]
  mapping: MappingInfo | null
  changedAt: Record<string, number> // dp id -> ms timestamp of last change (debug highlight)
  vehicle: VehicleSnapshot | null
  timer: ChargeTimerSnapshot | null
}

const HISTORY_STEP = 2 // seconds, matches backend
const HISTORY_MAX = 15 * 60 / HISTORY_STEP
const EVENTS_MAX = 200

type Action = { type: 'ws'; status: WsStatus } | { type: 'msg'; msg: ServerMessage }

const initial: ChargerStore = {
  ws: 'connecting',
  state: null,
  raw: { dps: {}, changed: {}, ts: 0 },
  history: [],
  events: [],
  mapping: null,
  changedAt: {},
  vehicle: null,
  timer: null,
}

function reducer(s: ChargerStore, a: Action): ChargerStore {
  if (a.type === 'ws') return { ...s, ws: a.status }
  const m = a.msg
  switch (m.type) {
    case 'snapshot':
      return {
        ...s,
        state: m.data.state,
        raw: m.data.raw,
        history: m.data.history,
        events: m.data.events.slice(-EVENTS_MAX),
        mapping: m.data.mapping,
        vehicle: m.data.vehicle,
        timer: m.data.timer,
      }
    case 'state': {
      let history = s.history
      const kw = m.data.power_kw
      const last = history[history.length - 1]
      if (kw !== null && (!last || m.data.updated_at - last[0] >= HISTORY_STEP)) {
        history = [...history, [m.data.updated_at, kw] as [number, number]].slice(-HISTORY_MAX)
      }
      return { ...s, state: m.data, history }
    }
    case 'raw': {
      const now = Date.now()
      const changedAt = { ...s.changedAt }
      for (const k of Object.keys(m.data.changed)) changedAt[k] = now
      return { ...s, raw: m.data, changedAt }
    }
    case 'log':
      return { ...s, events: [...s.events, m.data].slice(-EVENTS_MAX) }
    case 'mapping':
      return { ...s, mapping: m.data }
    case 'vehicle':
      return { ...s, vehicle: m.data }
    case 'timer':
      return { ...s, timer: m.data }
    default:
      return s
  }
}

/** Live charger data over WebSocket with automatic reconnect. */
export function useCharger(token: string): ChargerStore {
  const [store, dispatch] = useReducer(reducer, initial)
  const retry = useRef(0)

  useEffect(() => {
    let ws: WebSocket | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let ping: ReturnType<typeof setInterval> | undefined
    let disposed = false
    let refreshOnOpen = true

    // Only a user opening the panel should wake an idle charger. Background
    // reconnects and the browser's regular WebSocket pings stay server-local.
    const refresh = () => {
      if (document.visibilityState !== 'visible') return
      refreshOnOpen = ws?.readyState !== WebSocket.OPEN
      if (!refreshOnOpen) ws?.send('refresh')
    }

    const connect = () => {
      clearTimeout(timer)
      if (disposed || (ws && ws.readyState <= WebSocket.OPEN)) return
      dispatch({ type: 'ws', status: 'connecting' })
      ws = new WebSocket(wsUrl())
      ws.onopen = () => {
        if (disposed) return
        retry.current = 0
        dispatch({ type: 'ws', status: 'open' })
        if (refreshOnOpen) refresh()
        ping = setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send('ping'), 20_000)
      }
      ws.onmessage = (ev) => {
        try {
          dispatch({ type: 'msg', msg: JSON.parse(ev.data) as ServerMessage })
        } catch {
          /* ignore malformed frame */
        }
      }
      ws.onclose = (ev) => {
        clearInterval(ping)
        ws = null
        if (disposed) return
        if (ev.code === 4401) {
          dispatch({ type: 'ws', status: 'unauthorized' })
          return
        }
        dispatch({ type: 'ws', status: 'closed' })
        const delay = Math.min(10_000, 500 * 2 ** retry.current++)
        timer = setTimeout(connect, delay)
      }
    }

    // phones suspend sockets in the background — reconnect as soon as we're visible again
    const onVisible = (event: Event) => {
      if (document.visibilityState === 'visible') {
        retry.current = 0
        connect()
        if (event.type === 'visibilitychange') refresh()
      }
    }
    const onNavigate = () => {
      if (!location.hash || location.hash === '#charge') refresh()
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('hashchange', onNavigate)
    window.addEventListener('online', onVisible)
    connect()

    return () => {
      disposed = true
      clearTimeout(timer)
      clearInterval(ping)
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('hashchange', onNavigate)
      window.removeEventListener('online', onVisible)
      ws?.close()
    }
  }, [token])

  return store
}
