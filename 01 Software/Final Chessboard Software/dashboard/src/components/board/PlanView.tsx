/**
 * The plan, as a person would read it: the ordered things the board will do,
 * with the route each carried piece takes and how far along it is.
 */
import { ArrowRight, CircleDot, Hand, Magnet, MoveRight, Timer } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { PlanWire, StepKind } from '@/types/api'

const KIND_LABEL: Record<StepKind, string> = {
  transfer: 'move',
  capture: 'capture',
  park: 'clear the way',
  restore: 'put back',
  spawn: 'bring on',
  manual: 'by hand',
}

const KIND_STYLE: Record<StepKind, string> = {
  transfer: 'border-primary/40 bg-primary/10 text-primary',
  capture: 'border-destructive/40 bg-destructive/10 text-destructive',
  park: 'border-warning/50 bg-warning/10 text-warning',
  restore: 'border-warning/50 bg-warning/10 text-warning',
  spawn: 'border-success/50 bg-success/10 text-success',
  manual: 'border-border bg-muted text-muted-foreground',
}

export function PlanView({
  plan,
  progress,
}: {
  plan: PlanWire | null
  progress?: { i: number; n: number } | null
}) {
  if (!plan) {
    return (
      <p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
        No plan yet. Enter a move to see how the board would make it.
      </p>
    )
  }

  // Which step the board is on: segments are flat, so count them off.
  let consumed = 0
  const stepBounds = plan.steps.map((step) => {
    const start = consumed
    consumed += step.segments.length
    return { start, end: consumed }
  })
  const done = progress?.i ?? 0

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm font-semibold">{plan.san}</span>
        <Badge variant="secondary">
          <Timer /> ~{Math.round(plan.estimated_seconds)}s
        </Badge>
        <Badge variant="outline" className="tabular">
          {plan.carry_mm.toFixed(0)} mm carried
        </Badge>
        <Badge variant="outline" className="tabular">
          {plan.travel_mm.toFixed(0)} mm rapid
        </Badge>
        <Badge variant="outline">{plan.segment_count} segments</Badge>
        {plan.needs_operator && (
          <Badge variant="warning">
            <Hand /> needs you
          </Badge>
        )}
      </div>

      {progress && progress.n > 0 && (
        <div className="space-y-1">
          <div className="h-1.5 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-200"
              style={{ width: `${Math.min(100, (done / progress.n) * 100)}%` }}
            />
          </div>
          <p className="tabular text-xs text-muted-foreground">
            segment {done} of {progress.n}
          </p>
        </div>
      )}

      <ol className="space-y-2">
        {plan.steps.map((step, index) => {
          const bounds = stepBounds[index]
          const active = progress ? done > bounds.start && done < bounds.end : false
          const finished = progress ? done >= bounds.end : false
          return (
            <li
              key={index}
              className={cn(
                'rounded-lg border p-2.5 transition-colors',
                active && 'border-primary bg-primary/5 shadow-sm',
                finished && 'opacity-60',
              )}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={cn(
                    'rounded border px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide',
                    KIND_STYLE[step.kind],
                  )}
                >
                  {KIND_LABEL[step.kind]}
                </span>
                <span className="text-sm">{step.label}</span>
                {active && <CircleDot className="ml-auto size-4 animate-pulse text-primary" />}
              </div>
              {step.route.length > 1 && (
                <p className="mt-1.5 flex flex-wrap items-center gap-1 font-mono text-xs text-muted-foreground">
                  {step.route.map((cell, i) => (
                    <span key={i} className="flex items-center gap-1">
                      {i > 0 && <ArrowRight className="size-3" />}
                      <span className={cn(cell.startsWith('<') && 'italic opacity-70')}>{cell}</span>
                    </span>
                  ))}
                </p>
              )}
              {step.prompt && (
                <p className="mt-1.5 rounded bg-warning/10 p-2 text-xs text-warning">{step.prompt}</p>
              )}
            </li>
          )
        })}
      </ol>

      {plan.notes.length > 0 && (
        <ul className="space-y-1 text-xs text-muted-foreground">
          {plan.notes.map((note, index) => (
            <li key={index} className="flex gap-1.5">
              <MoveRight className="mt-0.5 size-3 shrink-0" />
              {note}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** A compact strip of the primitive segments, for the device page. */
export function SegmentStrip({ plan, done = 0 }: { plan: PlanWire; done?: number }) {
  const segments = plan.steps.flatMap((s) => s.segments)
  return (
    <div className="flex flex-wrap gap-1" aria-label="Segments">
      {segments.map((seg, index) => {
        const complete = index < done
        const icon =
          seg.t === 'grab' ? <Magnet className="size-3" /> :
          seg.t === 'release' ? <Magnet className="size-3 rotate-180" /> :
          seg.t === 'dwell' ? <Timer className="size-3" /> : null
        return (
          <span
            key={index}
            title={JSON.stringify(seg)}
            className={cn(
              'flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px]',
              seg.t === 'move' && seg.s === 'carry' && 'border-primary/50 bg-primary/10 text-primary',
              seg.t === 'move' && seg.s !== 'carry' && 'border-border bg-muted text-muted-foreground',
              seg.t !== 'move' && 'border-brass/50 bg-brass/10 text-brass',
              complete && 'opacity-40',
            )}
          >
            {icon}
            {seg.t === 'move' ? `${seg.x?.toFixed(0)},${seg.y?.toFixed(0)}` : seg.t}
          </span>
        )
      })}
    </div>
  )
}
