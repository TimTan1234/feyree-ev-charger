import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { ChevronsRight, Square, Zap } from 'lucide-react'

interface Props {
  label: string // e.g. "滑动开始充电"
  tone: 'go' | 'stop'
  disabled?: boolean
  busy?: boolean
  onConfirm: () => void
}

const KNOB = 52 // px
const PAD = 6
const THRESHOLD = 0.92

/** Anti-mistouch slider styled as a big pill: fires only after dragging the knob to the end. */
export function SlideToConfirm({ label, tone, disabled, busy, onConfirm }: Props) {
  const track = useRef<HTMLDivElement>(null)
  const [pos, _setPos] = useState(0) // 0..1
  const posRef = useRef(0)
  const setPos = (p: number) => {
    posRef.current = p
    _setPos(p)
  }
  const [dragging, setDragging] = useState(false)
  const start = useRef<{ x: number; pos: number } | null>(null)

  const maxTravel = () => (track.current ? track.current.clientWidth - KNOB - PAD * 2 : 1)

  const finish = (p: number) => {
    setDragging(false)
    start.current = null
    setPos(0) // while the command is in flight the knob is shown at the end via `busy`
    if (p >= THRESHOLD) {
      if (navigator.vibrate) navigator.vibrate(30)
      onConfirm()
    }
  }

  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    if (disabled || busy) return
    try {
      e.currentTarget.setPointerCapture(e.pointerId)
    } catch {
      /* synthetic / already-released pointer */
    }
    start.current = { x: e.clientX, pos: posRef.current }
    setDragging(true)
  }
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!start.current) return
    setPos(Math.min(1, Math.max(0, start.current.pos + (e.clientX - start.current.x) / maxTravel())))
  }
  const onUp = () => start.current && finish(posRef.current)

  const onKey = (e: KeyboardEvent) => {
    if (disabled || busy) return
    if (e.key === 'ArrowRight' || e.key === 'ArrowUp') {
      e.preventDefault()
      const p = Math.min(1, posRef.current + 0.25)
      if (p >= 1) finish(1)
      else setPos(p)
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown' || e.key === 'Escape') {
      e.preventDefault()
      setPos(0)
    }
  }

  const shown = busy ? 1 : pos
  const go = tone === 'go'
  const trackCls = go ? 'bg-accent text-accent-ink glow' : 'bg-card-3 text-ink ring-1 ring-crit/40'
  const knobCls = go ? 'bg-accent-ink text-accent' : 'bg-crit text-white'

  return (
    <div ref={track} className={`relative h-16 select-none overflow-hidden rounded-full touch-none ${trackCls} ${disabled ? 'opacity-35 saturate-50' : ''}`}>
      <span aria-hidden className="pointer-events-none absolute inset-0 flex items-center justify-center gap-1 pl-10 text-base font-bold" style={{ opacity: 1 - shown * 0.8 }}>
        {busy ? '指令发送中…' : label}
        {!busy && <ChevronsRight className="size-5 opacity-60" />}
      </span>
      <div
        role="slider"
        tabIndex={disabled ? -1 : 0}
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(shown * 100)}
        aria-valuetext={busy ? '发送中' : `${Math.round(pos * 100)}%`}
        aria-disabled={disabled || busy}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={() => finish(0)}
        onKeyDown={onKey}
        className={`absolute grid cursor-grab place-items-center rounded-full shadow-lg active:cursor-grabbing ${knobCls} ${dragging ? '' : 'transition-[left] duration-300 ease-out'}`}
        style={{ width: KNOB, height: KNOB, top: PAD, left: `calc(${shown} * (100% - ${KNOB + PAD * 2}px) + ${PAD}px)` }}
      >
        {busy ? <span className="text-lg">…</span> : go ? <Zap className="size-6" fill="currentColor" aria-hidden /> : <Square className="size-5" fill="currentColor" aria-hidden />}
      </div>
    </div>
  )
}
