/**
 * Calibration, in the order that makes each measurement mean something.
 *
 *   1. origin     -- the board has no endstops enabled, so everything is
 *                    measured from wherever you say the corner is
 *   2. scale      -- steps/mm lives in the firmware; this only *checks* it
 *   3. alignment  -- a1's centre, the one number that moves the squares
 *   4. piece base -- feeds the clearance figure, not the motion
 *
 * Steps 1, 3 and 4 take effect immediately and are written to the Pi's
 * config.json. Step 2 can only be fixed by reflashing, so it reports rather
 * than edits -- a steps/mm field here would look editable and change nothing.
 */
import { useEffect, useState } from 'react'
import { AlertTriangle, Crosshair, Ruler, SlidersHorizontal, Target } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useBoard } from '@/context/BoardContext'

/** Where the scale check starts, and how far it runs. */
const SCALE_FROM = 22
const SCALE_SPAN = 400
const NUDGES = [-1, -0.5, 0.5, 1]
const PARK_SQUARES = ['a1', 'e4', 'h8']

export function CalibrationCard() {
  const { snapshot, device, busy, setOrigin, gotoSquare, gotoPoint, calibrate } = useBoard()
  const cal = snapshot?.calibration
  const [square, setSquare] = useState('a1')
  const [rePark, setRePark] = useState(true)
  const [offsetX, setOffsetX] = useState('')
  const [offsetY, setOffsetY] = useState('')
  const [diameter, setDiameter] = useState('')

  useEffect(() => {
    if (cal) setDiameter(String(cal.piece_diameter_mm))
  }, [cal?.piece_diameter_mm])

  if (!cal) return null

  const live = !!device?.connected
  const blocked = !live || busy
  const homed = !!device?.state.homed
  const tight = cal.diagonal_clearance_mm <= 0

  /** Park over `square` again so you can see what a change did. */
  async function reveal() {
    if (rePark && !blocked) await gotoSquare(square)
  }

  async function nudge(axis: 'x' | 'y', by: number) {
    const key = axis === 'x' ? 'a1_center_x_mm' : 'a1_center_y_mm'
    const from = axis === 'x' ? cal!.a1_center_x_mm : cal!.a1_center_y_mm
    // Round to avoid 82.3 + 0.5 = 82.80000000000001 creeping into the config.
    if (await calibrate({ [key]: Math.round((from + by) * 100) / 100 })) await reveal()
  }

  /** Subtract a measured error: the head sitting +2 mm past centre means the
   *  target was 2 mm too high, so a1's centre is 2 mm lower than recorded. */
  async function correct() {
    const dx = offsetX.trim() ? Number(offsetX) : 0
    const dy = offsetY.trim() ? Number(offsetY) : 0
    if (!Number.isFinite(dx) || !Number.isFinite(dy) || (!dx && !dy)) return
    const ok = await calibrate({
      a1_center_x_mm: Math.round((cal!.a1_center_x_mm - dx) * 100) / 100,
      a1_center_y_mm: Math.round((cal!.a1_center_y_mm - dy) * 100) / 100,
    })
    if (ok) {
      setOffsetX('')
      setOffsetY('')
      await reveal()
    }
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
        <Badge variant={homed ? 'success' : 'destructive'}>
          {homed ? 'origin set' : 'no origin'}
        </Badge>
      </CardHeader>

      <CardContent className="space-y-5">
        {/* 1 ------------------------------------------------------ origin */}
        <section className="space-y-1.5">
          <Label className="flex items-center gap-1.5">
            <Crosshair className="size-4" /> 1 · Origin
          </Label>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant={homed ? 'outline' : 'default'}
              disabled={blocked}
              onClick={() => void setOrigin()}
            >
              Set origin here
            </Button>
            <p className="text-xs text-muted-foreground">
              Park the head over the home corner by hand first.
            </p>
          </div>
          {!homed && (
            <p className="text-xs text-destructive">
              Until the origin is set the board does not know where it is, and
              the travel limits are measured from the wrong place.
            </p>
          )}
        </section>

        {/* 2 ------------------------------------------------------- scale */}
        <section className="space-y-1.5 border-t pt-4">
          <Label className="flex items-center gap-1.5">
            <Ruler className="size-4" /> 2 · Scale check
            <span className="font-normal text-muted-foreground">
              — {cal.steps_per_mm} steps/mm
            </span>
          </Label>
          <div className="flex flex-wrap gap-1.5">
            <Button
              size="sm"
              variant="outline"
              disabled={blocked}
              onClick={() => void gotoPoint(SCALE_FROM, SCALE_FROM)}
            >
              Start
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={blocked}
              onClick={() => void gotoPoint(SCALE_FROM + SCALE_SPAN, SCALE_FROM)}
            >
              +{SCALE_SPAN} mm X
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={blocked}
              onClick={() => void gotoPoint(SCALE_FROM, SCALE_FROM + SCALE_SPAN)}
            >
              +{SCALE_SPAN} mm Y
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Press <strong>Start</strong>, mark where the magnet sits, then send
            it {SCALE_SPAN} mm and measure the actual travel. Measure over the
            full {SCALE_SPAN} mm, not one square — a 1% error is invisible at 40
            mm. If it is not {SCALE_SPAN} mm, the firmware's steps/mm is wrong:
            fix <code>MICROSTEPS</code>, <code>PULLEY_TEETH</code> or{' '}
            <code>BELT_PITCH_MM</code> in{' '}
            <code>firmware/chessboard_fw/config.h</code> and reflash. It cannot
            be corrected from here — the conversion happens on the ESP32.
          </p>
        </section>

        {/* 3 --------------------------------------------------- alignment */}
        <section className="space-y-2 border-t pt-4">
          <Label className="flex items-center gap-1.5">
            <Target className="size-4" /> 3 · Square alignment
          </Label>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-muted-foreground">Park over</span>
            {PARK_SQUARES.map((name) => (
              <Button
                key={name}
                size="sm"
                variant={square === name ? 'default' : 'outline'}
                className="font-mono"
                disabled={blocked}
                onClick={() => {
                  setSquare(name)
                  void gotoSquare(name)
                }}
              >
                {name}
              </Button>
            ))}
          </div>

          <div className="space-y-1.5 rounded-lg border p-2.5">
            {(['x', 'y'] as const).map((axis) => (
              <div key={axis} className="flex items-center gap-1.5">
                <span className="w-24 text-xs text-muted-foreground">
                  a1 centre {axis.toUpperCase()}
                </span>
                <span className="tabular w-16 text-sm font-medium">
                  {axis === 'x' ? cal.a1_center_x_mm : cal.a1_center_y_mm} mm
                </span>
                {NUDGES.map((by) => (
                  <Button
                    key={by}
                    size="sm"
                    variant="outline"
                    className="tabular flex-1 px-1"
                    disabled={blocked}
                    onClick={() => void nudge(axis, by)}
                  >
                    {by > 0 ? `+${by}` : by}
                  </Button>
                ))}
              </div>
            ))}
            <p className="text-xs text-muted-foreground">
              +X is towards the h file, +Y towards rank 8. h8 lands at{' '}
              <span className="tabular">
                {cal.h8_center_mm[0]}, {cal.h8_center_mm[1]} mm
              </span>
              .
            </p>
          </div>

          <div className="space-y-1.5 rounded-lg border p-2.5">
            <Label htmlFor="offset-x" className="text-xs">
              Or type the error: the head sits this far past the centre
            </Label>
            <div className="flex items-center gap-1.5">
              <Input
                id="offset-x"
                value={offsetX}
                onChange={(event) => setOffsetX(event.target.value)}
                placeholder="X"
                inputMode="decimal"
                className="tabular w-20"
                spellCheck={false}
              />
              <Input
                value={offsetY}
                onChange={(event) => setOffsetY(event.target.value)}
                placeholder="Y"
                inputMode="decimal"
                className="tabular w-20"
                spellCheck={false}
              />
              <Button
                size="sm"
                variant="outline"
                disabled={blocked || (!offsetX.trim() && !offsetY.trim())}
                onClick={() => void correct()}
              >
                Correct it
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              Measured in millimetres, signed. Applying subtracts it from a1's
              centre, so the next park lands on the engraved centre.
            </p>
          </div>

          <div className="flex items-center justify-between gap-3 rounded-lg border p-2.5">
            <Label htmlFor="repark" className="text-xs font-normal">
              Park over {square} again after each change, so you can see the
              effect
            </Label>
            <Switch id="repark" checked={rePark} onCheckedChange={setRePark} />
          </div>

          <p className="text-xs text-muted-foreground">
            If a1 and h8 are off by the same amount in the same direction, that
            is this number. If a1 is right and h8 drifts, it is the scale — go
            back to step 2.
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
          <p className={`text-xs ${tight ? 'text-destructive' : 'text-muted-foreground'}`}>
            {tight && <AlertTriangle className="mr-1 inline size-3.5" />}
            Diagonal clearance{' '}
            <span className="tabular font-medium">
              {cal.diagonal_clearance_mm} mm
            </span>{' '}
            — {cal.square_mm} mm pitch passes a neighbour at{' '}
            {(cal.square_mm * 0.7071).toFixed(1)} mm on a diagonal. Calipers on
            a real base, please; this is the number that decides whether a
            carried piece clips the one next to it. It does not affect motion.
          </p>
        </section>

        {cal.unreachable_cells.length > 0 && (
          <p className="flex gap-2 rounded-lg bg-destructive/10 p-2 text-xs text-destructive">
            <AlertTriangle className="size-4 shrink-0" />
            That a1 centre pushes these cells outside the travel envelope:{' '}
            {cal.unreachable_cells.join(', ')}.
          </p>
        )}

        <p className="text-xs text-muted-foreground">
          Saved to <code>{cal.config_path}</code>
          {cal.config_exists ? '' : ' (created on the first change)'}. Steps per
          millimetre and the square pitch are compiled into the firmware.
        </p>
      </CardContent>
    </Card>
  )
}
