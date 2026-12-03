/** Everything the Pi and the board have said, newest last. */
import { useEffect, useRef } from 'react'
import { AlertTriangle, CheckCircle2, Info, XCircle } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { LogLevel, LogWire } from '@/types/api'

const ICON: Record<LogLevel, React.ReactNode> = {
  info: <Info className="size-3.5 text-muted-foreground" />,
  success: <CheckCircle2 className="size-3.5 text-success" />,
  warning: <AlertTriangle className="size-3.5 text-warning" />,
  error: <XCircle className="size-3.5 text-destructive" />,
}

const SOURCE_STYLE: Record<string, string> = {
  board: 'bg-primary/10 text-primary',
  plan: 'bg-brass/15 text-brass',
  engine: 'bg-accent text-accent-foreground',
  session: 'bg-muted text-muted-foreground',
  operator: 'bg-warning/15 text-warning',
}

function time(at: number) {
  return new Date(at * 1000).toLocaleTimeString(undefined, {
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  })
}

export function LogFeed({ logs, className }: { logs: LogWire[]; className?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)

  useEffect(() => {
    const el = ref.current
    if (el && pinned.current) el.scrollTop = el.scrollHeight
  }, [logs.length])

  return (
    <div
      ref={ref}
      onScroll={(event) => {
        const el = event.currentTarget
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
      }}
      className={cn('scrollbar-thin overflow-y-auto rounded-lg border bg-muted/20 p-2', className)}
      aria-live="polite"
    >
      {logs.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">Nothing logged yet.</p>
      ) : (
        <ol className="space-y-0.5">
          {logs.map((entry) => (
            <li key={entry.id} className="flex items-start gap-2 rounded px-1 py-0.5 text-xs hover:bg-accent/40">
              <span className="tabular mt-0.5 shrink-0 text-muted-foreground">{time(entry.at)}</span>
              <span className="mt-0.5 shrink-0">{ICON[entry.level]}</span>
              <span
                className={cn(
                  'mt-0.5 shrink-0 rounded px-1.5 text-[10px] font-semibold uppercase tracking-wide',
                  SOURCE_STYLE[entry.source] ?? 'bg-muted text-muted-foreground',
                )}
              >
                {entry.source}
              </span>
              <span className={cn('min-w-0 break-words', entry.level === 'error' && 'text-destructive')}>
                {entry.message}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
