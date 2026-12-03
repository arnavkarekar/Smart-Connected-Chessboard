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

/** In capture order: along rank 1, then up the a file, then the far corner. */
const CORNERS: { name: CornerName; help: string }[] = [
  { name: 'a1', help: 'the home corner' },
  { name: 'h1', help: 'same rank, +X' },
  { name: 'a8', help: 'same file, +Y' },
  { name: 'h8', help: 'the far corner' },
]

type Captured = Partial<Record<CornerName, [number, number]>>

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
              Push the head into the home corner by hand first.
            </p>
          </div>
          <p className="text-xs text-muted-foreground">
            The drivers release after a second and a half idle, so it moves
            freely. Nothing else works until this is done — the firmware
            refuses every move with <code>E_NOT_HOMED</code> — and it is needed
            again after each power-up.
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

          <p className="text-xs text-muted-foreground">
            Put the magnet dead centre over each corner square by eye, then
            record it. Work down to the 0.5 mm step for the last millimetre —
            every square's position is derived from these four points.
          </p>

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
