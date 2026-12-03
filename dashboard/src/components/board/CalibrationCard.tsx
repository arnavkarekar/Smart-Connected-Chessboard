/**
 * Calibration: set home, then drive the head to the four corner squares and
 * record where they are.
 *
 * Four corner centres pin down everything the Pi needs to place a piece: where
 * a1 is, the pitch along each axis, and how far the plate is rotated relative
 * to the gantry. The arithmetic lives on the Pi (`/api/calibration/corners`);
 * this is the part you drive with the arrow keys.
 *
 * The head is moved by jogging, not by typing coordinates, because the whole
 * point is to put it over a square you are looking at.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertTriangle, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Check,
  Crosshair, Keyboard, RotateCcw, Ruler, SlidersHorizontal, Target, Unlock,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useBoard } from '@/context/BoardContext'
import type { CornerFit, CornerName } from '@/types/api'

const STEPS = [0.5, 1, 5, 10, 40]

/** Most a burst of key presses can add up to before it is capped, mm. */
const CAP_MM = 50

/**
 * The four corner squares, described by where they sit rather than by their
 * names -- a1 is NOT the home corner, which is off the board entirely, and
 * calling it that is the quickest way to get the whole fit a square out.
 */
const CORNERS: { name: CornerName; help: string }[] = [
  { name: 'a1', help: 'where you set the origin' },
  { name: 'h1', help: '7 squares right of a1' },
  { name: 'a8', help: '7 squares beyond a1' },
  { name: 'h8', help: 'opposite a1' },
]

type Captured = Partial<Record<CornerName, [number, number]>>

/** Which square is which, with a1 marked as the origin you set by hand. */
function CornerMap({ captured, next }: { captured: Captured; next?: CornerName }) {
  const spots: { name: CornerName; cx: number; cy: number }[] = [
    { name: 'a8', cx: 30, cy: 30 },
    { name: 'h8', cx: 110, cy: 30 },
    { name: 'a1', cx: 30, cy: 110 },
    { name: 'h1', cx: 110, cy: 110 },
  ]
  return (
    <svg viewBox="0 0 150 150" className="size-32 shrink-0" aria-hidden>
      <rect x="15" y="15" width="110" height="110" rx="2"
        className="fill-muted/40 stroke-border" strokeWidth="1.5" />
      {[1, 2, 3, 4, 5, 6, 7].map((i) => (
        <g key={i} className="stroke-border" strokeWidth="0.5" opacity="0.6">
          <line x1={15 + i * 13.75} y1="15" x2={15 + i * 13.75} y2="125" />
          <line x1="15" y1={15 + i * 13.75} x2="125" y2={15 + i * 13.75} />
        </g>
      ))}
      {spots.map(({ name, cx, cy }) => {
        const done = !!captured[name]
        const isNext = name === next
        return (
          <g key={name}>
            <circle cx={cx} cy={cy} r="11"
              className={done ? 'fill-primary' : isNext
                ? 'fill-primary/25 stroke-primary' : 'fill-background stroke-border'}
              strokeWidth="1.5" />
            <text x={cx} y={cy + 3.5} textAnchor="middle"
              className={done ? 'fill-primary-foreground' : 'fill-foreground'}
              style={{ fontSize: 9, fontWeight: 600 }}>
              {name}
            </text>
          </g>
        )
      })}
      {/* a1 is the origin, so the ring of off-board cells reads negative */}
      <text x="30" y="137" textAnchor="middle" style={{ fontSize: 7.5 }}
        className="fill-muted-foreground">
        origin 0,0
      </text>
      <text x="110" y="137" textAnchor="middle" style={{ fontSize: 7.5 }}
        className="fill-muted-foreground">
        +X
      </text>
      <text x="137" y="33" textAnchor="middle" style={{ fontSize: 7.5 }}
        className="fill-muted-foreground">
        +Y
      </text>
    </svg>
  )
}

export function CalibrationCard() {
  const {
    snapshot, device, busy, releaseMotors, setOrigin, jog, gotoSquare,
    calibrate, calibrateCorners,
  } = useBoard()
  const cal = snapshot?.calibration
  const [step, setStep] = useState(1)
  const [keys, setKeys] = useState(false)
  const [captured, setCaptured] = useState<Captured>({})
  const [fit, setFit] = useState<CornerFit | null>(null)
  const [warnings, setWarnings] = useState<string[]>([])
  const [diameter, setDiameter] = useState('')

  const live = !!device?.connected
  const homed = !!device?.state.homed
  const x = device?.state.x ?? 0
  const y = device?.state.y ?? 0

  useEffect(() => {
    if (cal) setDiameter(String(cal.piece_diameter_mm))
  }, [cal?.piece_diameter_mm])

  // A jog is a round trip to the board, so presses arrive faster than they
  // can be run. Dropping the ones that land mid-move would leave the head
  // behind your fingers -- the one thing you cannot have when you are trying
  // to stop on a square centre -- so they are added up and sent as one move
  // the moment the previous one finishes.
  const pending = useRef<[number, number]>([0, 0])
  const inFlight = useRef(false)

  const flush = useCallback(async () => {
    if (inFlight.current) return
    inFlight.current = true
    try {
      while (pending.current[0] || pending.current[1]) {
        const [dx, dy] = pending.current
        pending.current = [0, 0]
        await jog(dx, dy)
      }
    } finally {
      inFlight.current = false
    }
  }, [jog])

  const nudge = useCallback(
    (dx: number, dy: number) => {
      if (!live || !homed) return
      // Cap what can pile up, so a stuck key cannot turn into a 600 mm move.
      const clamp = (value: number) => Math.max(-CAP_MM, Math.min(CAP_MM, value))
      pending.current = [
        clamp(pending.current[0] + dx),
        clamp(pending.current[1] + dy),
      ]
      void flush()
    },
    [live, homed, flush],
  )

  // Arrow keys drive the head. Only while the switch is on, so the rest of the
  // dashboard keeps its arrow keys, and never while a move is still running --
  // held-down repeats would otherwise queue up a pile of jogs.
  useEffect(() => {
    if (!keys) return
    function onKey(event: KeyboardEvent) {
      const moves: Record<string, [number, number]> = {
        ArrowRight: [step, 0],
        ArrowLeft: [-step, 0],
        ArrowUp: [0, step],
        ArrowDown: [0, -step],
      }
      const move = moves[event.key]
      if (!move) return
      event.preventDefault()
      if (event.repeat) return
      nudge(move[0], move[1])
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [keys, step, nudge])

  if (!cal) return null

  const allFour = CORNERS.every((corner) => captured[corner.name])
  const next = CORNERS.find((corner) => !captured[corner.name])

  async function apply() {
    if (!allFour) return
    const result = await calibrateCorners(captured as Record<CornerName, [number, number]>)
    if (!result) return
    setFit(result.fit)
    setWarnings(result.warnings)
  }

  async function applyDiameter() {
    const value = Number(diameter)
    if (!Number.isFinite(value) || value <= 0) return
    await calibrate({ piece_diameter_mm: value })
  }

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-2 pb-3">
        <CardTitle className="flex items-center gap-2 text-sm">
          <SlidersHorizontal className="size-4" /> Calibration
        </CardTitle>
        <div className="flex gap-1.5">
          {!live && <Badge variant="destructive">not connected</Badge>}
          <Badge variant={homed ? 'success' : 'destructive'}>
            {homed ? 'origin set' : 'no origin'}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-5">
        {/* 1 -------------------------------------------------------- home */}
        <section className="space-y-2">
          <Label className="flex items-center gap-1.5">
            <Crosshair className="size-4" /> 1 · Put the origin on a1
          </Label>

          <ol className="space-y-2 text-xs text-muted-foreground">
            <li className="flex items-start gap-2">
              <span className="mt-1 flex size-4 shrink-0 items-center justify-center
                rounded-full bg-muted text-[10px] font-semibold text-foreground">1</span>
              <div className="space-y-1">
                <Button size="sm" variant="outline" disabled={!live || busy}
                  onClick={() => void releaseMotors()}>
                  <Unlock /> Release motors
                </Button>
                <p>Cuts the current to the steppers so the head pushes freely.</p>
              </div>
            </li>
            <li className="flex items-start gap-2">
              <span className="mt-1 flex size-4 shrink-0 items-center justify-center
                rounded-full bg-muted text-[10px] font-semibold text-foreground">2</span>
              <p className="pt-1">
                Slide the head by hand until the magnet sits in the{' '}
                <strong>middle of a1</strong>.
              </p>
            </li>
            <li className="flex items-start gap-2">
              <span className="mt-1 flex size-4 shrink-0 items-center justify-center
                rounded-full bg-muted text-[10px] font-semibold text-foreground">3</span>
              <div className="space-y-1">
                <Button size="sm" variant={homed ? 'outline' : 'default'}
                  disabled={!live || busy} onClick={() => void setOrigin()}>
                  Set origin here
                </Button>
                <p>
                  This spot becomes a1, and the board's zero. Everything else is
                  measured from it, so travel back towards the frame reads
                  negative — that is where captured pieces live.
                </p>
              </div>
            </li>
          </ol>

          <p className="text-xs text-muted-foreground">
            Needed again after every power-up: the board forgets where it is,
            and refuses to move until you tell it.
          </p>
        </section>

        {/* 2 ------------------------------------------------------ corners */}
        <section className="space-y-2 border-t pt-4">
          <div className="flex items-center justify-between gap-2">
            <Label className="flex items-center gap-1.5">
              <Keyboard className="size-4" /> 2 · Record the four corners
            </Label>
            <div className="flex items-center gap-2">
              <Label htmlFor="keys" className="text-xs font-normal">
                Arrow keys
              </Label>
              <Switch id="keys" checked={keys} onCheckedChange={setKeys} />
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 rounded-lg border p-2.5">
            <div>
              <p className="text-xs text-muted-foreground">Head is at</p>
              <p className="tabular text-lg font-medium">
                {x.toFixed(1)}, {y.toFixed(1)} mm
              </p>
            </div>
            <div className="grid grid-cols-3 gap-1">
              <span />
              <Button size="sm" variant="outline" disabled={!live || !homed}
                onClick={() => nudge(0, step)}>
                <ArrowUp />
              </Button>
              <span />
              <Button size="sm" variant="outline" disabled={!live || !homed}
                onClick={() => nudge(-step, 0)}>
                <ArrowLeft />
              </Button>
              <Button size="sm" variant="outline" disabled={!live || !homed}
                onClick={() => nudge(0, -step)}>
                <ArrowDown />
              </Button>
              <Button size="sm" variant="outline" disabled={!live || !homed}
                onClick={() => nudge(step, 0)}>
                <ArrowRight />
              </Button>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <span className="w-10 text-xs text-muted-foreground">Step</span>
            {STEPS.map((value) => (
              <Button
                key={value}
                size="sm"
                variant={step === value ? 'default' : 'outline'}
                className="tabular flex-1 px-1"
                onClick={() => setStep(value)}
              >
                {value}
              </Button>
            ))}
            <span className="text-xs text-muted-foreground">mm</span>
          </div>

          <div className="flex items-start gap-3 rounded-lg border p-2.5">
            <CornerMap captured={captured} next={next?.name} />
            <div className="space-y-1.5 text-xs text-muted-foreground">
              <p>
                Drive the magnet to the <strong>middle of each corner
                square</strong> and record it there. Not the corner of the
                square, and not the corner of the plate — the centre of the
                square, where a piece would stand.
              </p>
              <p>
                Start on the big steps, then drop to 0.5 mm to settle the last
                millimetre. Every square on the board is worked out from these
                four points, so they are worth getting right.
              </p>
              {next && (
                <p className="font-medium text-foreground">
                  Next: drive to {next.name} — {next.help}.
                </p>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            {CORNERS.map(({ name, help }) => {
              const at = captured[name]
              return (
                <div key={name} className="flex items-center gap-1.5 rounded-lg border p-2">
                  <Button
                    size="sm"
                    variant={at ? 'outline' : 'default'}
                    className="font-mono"
                    disabled={!live || !homed}
                    onClick={() => setCaptured((prev) => ({ ...prev, [name]: [x, y] }))}
                  >
                    {at ? <Check /> : null} {name}
                  </Button>
                  <span className="tabular min-w-0 flex-1 truncate text-xs text-muted-foreground">
                    {at ? `${at[0].toFixed(1)}, ${at[1].toFixed(1)}` : help}
                  </span>
                </div>
              )
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" disabled={!allFour || busy} onClick={() => void apply()}>
              Apply all four
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={!Object.keys(captured).length}
              onClick={() => {
                setCaptured({})
                setFit(null)
                setWarnings([])
              }}
            >
              <RotateCcw /> Clear
            </Button>
            {!allFour && (
              <span className="text-xs text-muted-foreground">
                {CORNERS.filter((c) => captured[c.name]).length} of 4 recorded
              </span>
            )}
          </div>

          {fit && (
            <div className="space-y-1 rounded-lg border p-2.5 text-xs">
              <p className="font-medium">What those corners said</p>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5">
                <dt className="text-muted-foreground">a1 centre</dt>
                <dd className="tabular text-right">
                  {fit.a1_center_x_mm}, {fit.a1_center_y_mm} mm
                </dd>
                <dt className="text-muted-foreground">Pitch applied</dt>
                <dd className="tabular text-right">{fit.square_mm} mm</dd>
                <dt className="text-muted-foreground">Pitch X / Y</dt>
                <dd className="tabular text-right">
                  {fit.pitch_x_mm} / {fit.pitch_y_mm} mm
                </dd>
                <dt className="text-muted-foreground">Rotation</dt>
                <dd className="tabular text-right">{fit.rotation_x_deg}°</dd>
                <dt className="text-muted-foreground">Worst corner off by</dt>
                <dd className="tabular text-right">{fit.worst_residual_mm} mm</dd>
              </dl>
            </div>
          )}

          {warnings.map((text) => (
            <p key={text} className="flex gap-2 rounded-lg bg-destructive/10 p-2 text-xs text-destructive">
              <AlertTriangle className="size-4 shrink-0" />
              {text}
            </p>
          ))}
        </section>

        {/* 3 ------------------------------------------------------- check */}
        <section className="space-y-1.5 border-t pt-4">
          <Label className="flex items-center gap-1.5">
            <Target className="size-4" /> 3 · Check it
          </Label>
          <div className="flex flex-wrap items-center gap-1.5">
            {['a1', 'h1', 'a8', 'h8', 'e4', 'd5'].map((name) => (
              <Button
                key={name}
                size="sm"
                variant="outline"
                className="font-mono"
                disabled={!live || busy || !homed}
                onClick={() => void gotoSquare(name)}
              >
                {name}
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            Send the head to a few squares and watch where it lands. It should
            stop dead centre every time, the corners included. If one corner is
            good and the opposite one is out, record the four corners again —
            one of them was off.
          </p>
        </section>

        {/* 4 ---------------------------------------------------- the base */}
        <section className="space-y-1.5 border-t pt-4">
          <Label htmlFor="diameter" className="flex items-center gap-1.5">
            <Ruler className="size-4" /> 4 · Piece base
          </Label>
          <div className="flex items-center gap-2">
            <Input
              id="diameter"
              value={diameter}
              onChange={(event) => setDiameter(event.target.value)}
              inputMode="decimal"
              className="tabular w-24"
              spellCheck={false}
            />
            <span className="text-xs text-muted-foreground">mm diameter</span>
            <Button
              size="sm"
              variant="outline"
              disabled={busy || Number(diameter) === cal.piece_diameter_mm}
              onClick={() => void applyDiameter()}
            >
              Apply
            </Button>
          </div>
          <p className={`text-xs ${cal.diagonal_clearance_mm <= 0 ? 'text-destructive' : 'text-muted-foreground'}`}>
            {cal.diagonal_clearance_mm <= 0 && (
              <AlertTriangle className="mr-1 inline size-3.5" />
            )}
            Diagonal clearance{' '}
            <span className="tabular font-medium">{cal.diagonal_clearance_mm} mm</span>.
            Calipers on a real base — this decides whether a carried piece clips
            the one beside it. It does not affect motion.
          </p>
        </section>

        <p className="text-xs text-muted-foreground">
          Saved to <code>{cal.config_path}</code>
          {cal.config_exists ? '' : ' (created on the first change)'}. Steps per
          millimetre is compiled into the firmware: if the measured pitch is not
          the pitch on the plate, that is the number to fix, in{' '}
          <code>firmware/chessboard_fw/config.h</code>.
        </p>
      </CardContent>
    </Card>
  )
}
