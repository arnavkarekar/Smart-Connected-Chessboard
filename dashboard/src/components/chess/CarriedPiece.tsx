/**
 * The piece the gantry is carrying, drawn where the gantry actually is.
 *
 * While a move runs, the digital board still shows the position before it --
 * nothing commits until the board reports the move done -- so the piece sits
 * on its old square and nothing appears to happen for several seconds. This
 * puts a copy of it under the magnet instead, following the head across the
 * board in real time, so you can watch the move happen and see at a glance
 * whether the gantry is going where you expected.
 *
 * It is driven by the head position the board reports, not by a guess at how
 * far along the plan should be, so it tells you the truth about where the
 * machine is.
 */
import { useMemo } from 'react'
import { chessFromFen } from '@/lib/chess'
import type { BoardOrientation } from '@/types/game'
import type { DeviceWire, GeometryWire, PlanWire } from '@/types/api'
import { cn } from '@/lib/utils'

const GLYPH: Record<string, string> = {
  wk: '♔', wq: '♕', wr: '♖', wb: '♗', wn: '♘', wp: '♙',
  bk: '♚', bq: '♛', br: '♜', bb: '♝', bn: '♞', bp: '♟',
}

interface Props {
  device: DeviceWire
  geometry: GeometryWire
  plan: PlanWire | null
  /** The position as it was before the running move. */
  fen: string
  orientation: BoardOrientation
  /** Segment index the board is on, as the plan reports it. */
  segment?: number | null
}

export function CarriedPiece({
  device, geometry, plan, fen, orientation, segment,
}: Props) {
  const { x, y, magnet } = device.state

  /** Which step owns the segment now running, and so which piece is held. */
  const step = useMemo(() => {
    if (!plan || segment == null) return null
    let seen = 0
    for (const s of plan.steps) {
      if (segment < seen + s.segments.length) return s
      seen += s.segments.length
    }
    return plan.steps[plan.steps.length - 1] ?? null
  }, [plan, segment])

  const glyph = useMemo(() => {
    if (!step?.from) return null
    // Only squares carry a piece we can name; a graveyard cell has no letter.
    if (!/^[a-h][1-8]$/.test(step.from)) return null
    try {
      const piece = chessFromFen(fen).get(step.from as never)
      if (!piece) return null
      return GLYPH[`${piece.color}${piece.type}`] ?? null
    } catch {
      return null
    }
  }, [step, fen])

  // The magnet is off between pick-ups, and an empty magnet carries nothing.
  if (!magnet || !glyph) return null

  const [ax, ay] = geometry.a1_center_mm
  const file = (x - ax) / geometry.square_mm
  const rank = (y - ay) / geometry.square_mm
  // The board is eight squares wide, a1 at its bottom-left for white.
  const left = orientation === 'white' ? (file + 0.5) / 8 : (7.5 - file) / 8
  const top = orientation === 'white' ? (7.5 - rank) / 8 : (rank + 0.5) / 8
  // Off the 64 squares is the graveyard, which is not on this board at all.
  if (left < -0.06 || left > 1.06 || top < -0.06 || top > 1.06) return null

  return (
    <div
      className="pointer-events-none absolute z-10 grid -translate-x-1/2 -translate-y-1/2 place-items-center"
      style={{ left: `${left * 100}%`, top: `${top * 100}%`, width: '12.5%', height: '12.5%' }}
      aria-hidden
    >
      <span className="absolute inset-[12%] rounded-full bg-primary/25 ring-2 ring-primary" />
      <span className={cn('relative text-[min(7vw,2.6rem)] leading-none drop-shadow',
                          glyph === glyph.toLowerCase() ? 'text-foreground' : 'text-foreground')}>
        {glyph}
      </span>
    </div>
  )
}
