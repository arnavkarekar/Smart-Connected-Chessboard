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
  Crosshair, Keyboard, RotateCcw, Ruler, SlidersHorizontal,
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
  { name: 'a1', help: 'nearest home' },
  { name: 'h1', help: '7 squares right of a1' },
  { name: 'a8', help: '7 squares beyond a1' },
  { name: 'h8', help: 'opposite a1' },
]

type Captured = Partial<Record<CornerName, [number, number]>>

/** Which square is which, and where home sits relative to them. */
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
      {/* home: off the board, diagonally out from a1 */}
      <circle cx="7" cy="143" r="3.5" className="fill-foreground" />
      <text x="13" y="146" style={{ fontSize: 8 }} className="fill-muted-foreground">
        home
      </text>
      <path d="M 9 139 L 23 123" className="stroke-muted-foreground"
        strokeWidth="1" strokeDasharray="2 2" />
    </svg>
  )
}

export function CalibrationCard() {
  const {
    snapshot, device, busy, setOrigin, jog, calibrate, calibrateCorners,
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
            {homed ? 'home set' : 'no home'}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-5">
        {/* 1 -------------------------------------------------------- home */}
        <section className="space-y-1.5">
          <Label className="flex items-center gap-1.5">
            <Crosshair className="size-4" /> 1 · Set home
          </Label>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant={homed ? 'outline' : 'default'}
              disabled={!live || busy}
              onClick={() => void setOrigin()}
            >
              Set home here
            </Button>
            <p className="text-xs text-muted-foreground">
              Push the head to the end of its travel first.
            </p>
          </div>
          <p className="text-xs text-muted-foreground">
            By hand: the motors let go after a second and a half, so the head
            pushes freely. Send it as far as it goes in <em>both</em>{' '}
            directions, until it stops against the frame, and press the button.
          </p>
          <p className="text-xs text-muted-foreground">
            <strong>Home is not a square.</strong> It is the corner of the
            gantry's travel, off the board completely — roughly 80 mm out from
            the middle of a1, diagonally. It only tells the board where zero
            is, so it does not need to be accurate; it needs to be the same
            place every time, which is why you push it until it stops. Repeat
            after every power-up. Nothing moves until you do.
          </p>
        </section>

        {/* 2 ------------------------------------------------------ corners */}
        <section className="space-y-2 border-t pt-4">
          <div className="flex items-center justify-between gap-2">
            <Label className="flex items-center gap-1.5">
              <Keyboard className="size-4" /> 2 · Drive to each corner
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

        {/* 3 ---------------------------------------------------- the base */}
        <section className="space-y-1.5 border-t pt-4">
          <Label htmlFor="diameter" className="flex items-center gap-1.5">
            <Ruler className="size-4" /> 3 · Piece base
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
