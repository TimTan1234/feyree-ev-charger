import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'

type Tone = 'info' | 'error' | 'success'
interface Toast { id: number; tone: Tone; text: string }

const ToastCtx = createContext<(text: string, tone?: Tone) => void>(() => {})
export const useToast = () => useContext(ToastCtx)

let seq = 0

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((text: string, tone: Tone = 'info') => {
    const id = ++seq
    setToasts((t) => [...t.slice(-2), { id, tone, text }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === 'error' ? 5000 : 2500)
  }, [])
  const toneCls: Record<Tone, string> = {
    info: 'border-line',
    success: 'border-good/60',
    error: 'border-crit/70',
  }
  const icon: Record<Tone, string> = { info: 'ℹ', success: '✓', error: '⚠' }
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 top-[max(env(safe-area-inset-top),0.75rem)] z-50 flex flex-col items-center gap-2 px-4">
        {toasts.map((t) => (
          <div key={t.id} role="status" className={`pointer-events-auto max-w-md rounded-xl border bg-card-2/95 px-4 py-2.5 text-sm text-ink shadow-lg backdrop-blur ${toneCls[t.tone]}`}>
            <span aria-hidden className="mr-2">{icon[t.tone]}</span>
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}
