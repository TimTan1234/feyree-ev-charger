import { CalendarClock, Cpu, LineChart, Zap, type LucideIcon } from 'lucide-react'

export type View = 'charge' | 'monitor' | 'schedule' | 'device'

export const VIEWS: { id: View; label: string; icon: LucideIcon }[] = [
  { id: 'charge', label: '充电', icon: Zap },
  { id: 'monitor', label: '监控', icon: LineChart },
  { id: 'schedule', label: '预约', icon: CalendarClock },
  { id: 'device', label: '设备', icon: Cpu },
]

/** Square-tile bottom navigation (page navigation → <nav> + aria-current, not ARIA tabs). */
export function BottomNav({ current }: { current: View }) {
  return (
    <nav aria-label="主导航" className="fixed inset-x-0 bottom-0 z-30 bg-gradient-to-t from-page via-page/95 to-transparent pb-[max(env(safe-area-inset-bottom),0.75rem)] pt-6">
      <ul className="mx-auto grid max-w-md grid-cols-4 gap-3 px-4">
        {VIEWS.map(({ id, label, icon: Icon }) => {
          const active = id === current
          return (
            <li key={id}>
              <a
                href={`#${id}`}
                aria-current={active ? 'page' : undefined}
                className={`relative flex h-[68px] flex-col items-center justify-center gap-1 rounded-2xl text-xs font-semibold ring-1 ${
                  active ? 'bg-accent text-accent-ink ring-accent glow' : 'bg-card text-ink-2 ring-white/[0.05] hover:text-ink'
                }`}
              >
                <Icon className="size-5" strokeWidth={2.3} aria-hidden />
                {label}
                {active && <span aria-hidden className="absolute bottom-1.5 h-1 w-4 rounded-full bg-accent-ink/70" />}
              </a>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
