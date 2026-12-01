import type { ReactNode } from 'react'

export function Card({ title, aside, children, className = '' }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-3xl bg-card p-4 ring-1 ring-white/[0.04] ${className}`}>
      {(title || aside) && (
        <header className="mb-3 flex items-center justify-between gap-2">
          {title && <h2 className="text-sm font-semibold text-ink-2">{title}</h2>}
          {aside}
        </header>
      )}
      {children}
    </section>
  )
}

/** Square icon badge on the mint ramp (icon cards in the reference design). */
export function IconBadge({ children, tone = 'accent' }: { children: ReactNode; tone?: 'accent' | 'warn' | 'crit' | 'muted' }) {
  const cls = {
    accent: 'bg-accent text-accent-ink glow',
    warn: 'bg-warn text-black',
    crit: 'bg-crit text-white',
    muted: 'bg-card-3 text-ink-2',
  }[tone]
  return <span aria-hidden className={`grid size-10 shrink-0 place-items-center rounded-xl ${cls}`}>{children}</span>
}

export function StatCard({ icon, label, value, unit, tone }: { icon: ReactNode; label: string; value: string; unit?: string; tone?: 'accent' | 'warn' | 'crit' | 'muted' }) {
  return (
    <div className="flex items-center gap-3 rounded-3xl bg-card p-3.5 ring-1 ring-white/[0.04]">
      <IconBadge tone={tone}>{icon}</IconBadge>
      <div className="min-w-0">
        <div className="truncate text-xs text-ink-2">{label}</div>
        <div className="whitespace-nowrap text-lg font-bold text-ink">
          {value}
          {unit && <span className="ml-1 text-sm font-medium text-ink-2">{unit}</span>}
        </div>
      </div>
    </div>
  )
}
