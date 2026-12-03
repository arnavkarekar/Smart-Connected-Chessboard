/**
 * A plan view of the machine, in real millimetres.
 *
 * Draws the 8x8 playing area, the off-board margin ring where captured and
 * parked pieces live, the gantry head where the Pi last saw it, and the route
 * the carried piece is taking. Because every carried leg runs centre to centre,
 * the route is drawn as straight lines between cell centres -- which is exactly
 * what the hardware does.
 */
import { useMemo } from 'react'
import { useSettings } from '@/context/SettingsContext'
import { BOARD_THEMES } from '@/lib/boardThemes'
import { cn } from '@/lib/utils'
import type { GeometryWire, PlanWire, StepKind } from '@/types/api'

const FILES = 'abcdefgh'

const STEP_COLOUR: Record<StepKind, string> = {
  transfer: 'var(--color-primary)',
  capture: 'var(--color-destructive)',
  park: 'var(--color-warning)',
  restore: 'var(--color-warning)',
  spawn: 'var(--color-success)',
  manual: 'var(--color-muted-foreground)',
}

interface Props {
  geometry: GeometryWire
  x: number
  y: number
  magnet: boolean
  homed: boolean
  plan?: PlanWire | null
  /** Highlighted route index, for stepping through a plan. */
  graveyard?: { cell: string; piece: string }[]
  className?: string
}

/** "e4" or "<-1,3>" -> cell indices. */
function parseCell(label: string): { file: number; rank: number } | null {
  const margin = /^<(-?\d+),(-?\d+)>$/.exec(label)
  if (margin) return { file: Number(margin[1]), rank: Number(margin[2]) }
  if (label.length === 2 && FILES.includes(label[0])) {
    return { file: FILES.indexOf(label[0]), rank: Number(label[1]) - 1 }
  }
  return null
}

export function GantryView({
  geometry, x, y, magnet, homed, plan, graveyard = [], className,
}: Props) {
  const { settings } = useSettings()
  const theme = BOARD_THEMES[settings.boardTheme]

  const [xMin, xMax] = geometry.envelope_mm.x
  const [yMin, yMax] = geometry.envelope_mm.y
  const pitch = geometry.square_mm
  const [a1x, a1y] = geometry.a1_center_mm
  const [lo, hi] = geometry.cell_index_range

  const centre = (file: number, rank: number) => ({
    cx: a1x + pitch * file,
    cy: a1y + pitch * rank,
  })

  const routes = useMemo(() => {
    if (!plan || !settings.showPlannedPath) return []
    return plan.steps
      .filter((step) => step.route.length > 1)
      .map((step) => ({
        kind: step.kind,
        label: step.label,
        points: step.route
          .map(parseCell)
          .filter((c): c is { file: number; rank: number } => c !== null)
          .map(({ file, rank }) => centre(file, rank)),
      }))
      .filter((r) => r.points.length > 1)
  }, [plan, settings.showPlannedPath, a1x, a1y, pitch])

  const cells: { file: number; rank: number; onBoard: boolean }[] = []
  for (let rank = lo; rank <= hi; rank++) {
    for (let file = lo; file <= hi; file++) {
      const onBoard = file >= 0 && file <= 7 && rank >= 0 && rank <= 7
      cells.push({ file, rank, onBoard })
    }
  }

  const half = pitch / 2

  return (
    <div className={cn('w-full', className)}>
      <svg
        viewBox={`${xMin} ${yMin} ${xMax - xMin} ${yMax - yMin}`}
        className="w-full rounded-lg border bg-muted/30"
        role="img"
        aria-label={`Gantry at ${x.toFixed(0)}, ${y.toFixed(0)} millimetres`}
      >
        {/* Millimetres increase upward on the machine but downward in SVG. */}
        <g transform={`translate(0, ${yMin + yMax}) scale(1, -1)`}>
          {cells.map(({ file, rank, onBoard }) => {
            const { cx, cy } = centre(file, rank)
            const dark = (file + rank) % 2 === 0
            return (
              <rect
                key={`${file},${rank}`}
                x={cx - half}
                y={cy - half}
                width={pitch}
                height={pitch}
                fill={onBoard ? (dark ? theme.dark : theme.light) : 'transparent'}
                stroke={onBoard ? 'none' : 'currentColor'}
                strokeWidth={onBoard ? 0 : 0.6}
                strokeDasharray={onBoard ? undefined : '3 3'}
                className={onBoard ? undefined : 'text-border'}
              />
            )
          })}

          {/* The playing area's edge, as cut in the acrylic. */}
          <rect
            x={a1x - half}
            y={a1y - half}
            width={pitch * 8}
            height={pitch * 8}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.2}
            className="text-foreground/40"
          />

          {graveyard.map(({ cell, piece }) => {
            const parsed = parseCell(cell)
            if (!parsed) return null
            const { cx, cy } = centre(parsed.file, parsed.rank)
            return (
              <circle
                key={cell}
                cx={cx}
                cy={cy}
                r={geometry.piece_diameter_mm / 2}
                fill={piece === piece.toUpperCase() ? '#f8fafc' : '#1f2937'}
                stroke="currentColor"
                strokeWidth={0.8}
                className="text-foreground/50"
              />
            )
          })}

          {routes.map((route, index) => (
            <g key={index}>
              <polyline
                points={route.points.map((p) => `${p.cx},${p.cy}`).join(' ')}
                fill="none"
                stroke={STEP_COLOUR[route.kind]}
                strokeWidth={3}
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeDasharray={route.kind === 'park' || route.kind === 'restore' ? '8 5' : undefined}
                opacity={0.85}
              />
              {route.points.map((p, i) => (
                <circle
                  key={i}
                  cx={p.cx}
                  cy={p.cy}
                  r={i === 0 || i === route.points.length - 1 ? 4.5 : 2.5}
                  fill={STEP_COLOUR[route.kind]}
                />
              ))}
            </g>
          ))}

          {/* The head. Filled when the magnet is on and a piece is attached. */}
          <g>
            <line x1={xMin} y1={y} x2={xMax} y2={y} stroke="currentColor" strokeWidth={0.5}
                  strokeDasharray="4 4" className="text-primary/40" />
            <line x1={x} y1={yMin} x2={x} y2={yMax} stroke="currentColor" strokeWidth={0.5}
                  strokeDasharray="4 4" className="text-primary/40" />
            <circle
              cx={x}
              cy={y}
              r={11}
              fill={magnet ? 'var(--color-primary)' : 'transparent'}
              stroke="var(--color-primary)"
              strokeWidth={3}
            />
            {!homed && (
              <circle cx={x} cy={y} r={18} fill="none" stroke="var(--color-warning)"
                      strokeWidth={2} strokeDasharray="5 4" />
            )}
          </g>
        </g>

        {/* File and rank letters, drawn unflipped so they read the right way up. */}
        <g className="fill-muted-foreground" fontSize={11} textAnchor="middle">
          {FILES.split('').map((name, file) => (
            <text key={name} x={a1x + pitch * file} y={yMax - (a1y - pitch) + 4}>
              {name}
            </text>
          ))}
          {Array.from({ length: 8 }, (_, rank) => (
            <text key={rank} x={a1x - pitch} y={yMax - (a1y + pitch * rank) + 4}>
              {rank + 1}
            </text>
          ))}
        </g>
      </svg>

      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="tabular">
          head <strong className="text-foreground">{x.toFixed(1)}, {y.toFixed(1)}</strong> mm
        </span>
        <span className="flex items-center gap-1.5">
          <span className={cn('size-2 rounded-full', magnet ? 'bg-primary' : 'bg-muted-foreground/40')} />
          magnet {magnet ? 'on' : 'off'}
        </span>
        {!homed && <span className="text-warning">position unknown — home or set the origin</span>}
        {routes.length > 0 && (
          <span className="ml-auto flex items-center gap-3">
            {[...new Set(routes.map((r) => r.kind))].map((kind) => (
              <span key={kind} className="flex items-center gap-1">
                <span className="h-0.5 w-4 rounded" style={{ background: STEP_COLOUR[kind] }} />
                {kind}
              </span>
            ))}
          </span>
        )}
      </div>
    </div>
  )
}
