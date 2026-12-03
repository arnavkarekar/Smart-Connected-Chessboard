/**
 * The machine itself: connection, where the head is, manual control, the
 * geometry and speeds the two sides have agreed on, and the log.
 */
import { useState } from 'react'
import { AlertTriangle, Bug, Gauge, Grid3x3, Move, ScrollText, Target } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PageContainer } from '@/components/layout/PageContainer'
import { CalibrationCard } from '@/components/board/CalibrationCard'
import { ConnectionCard } from '@/components/board/ConnectionCard'
import { SandboxCard } from '@/components/board/SandboxCard'
import { GantryView } from '@/components/board/GantryView'
import { JogPad } from '@/components/board/JogPad'
import { LogFeed } from '@/components/board/LogFeed'
import { PlanView, SegmentStrip } from '@/components/board/PlanView'
import { useBoard } from '@/context/BoardContext'

export default function Board() {
  const {
    snapshot, device, game, logs, activePlan, previewPlan, progress,
    gotoSquare, injectFault, setDryRun, busy,
  } = useBoard()
  const [square, setSquare] = useState('e4')

  if (!snapshot || !device) {
    return (
      <PageContainer title="Board">
        <ConnectionCard />
      </PageContainer>
    )
  }

  const { geometry, motion, routing, connection } = snapshot
  const state = device.state
  const plan = activePlan ?? previewPlan

  return (
    <PageContainer
      title="Board"
      description="The CoreXY gantry, the electromagnet, and what the Pi has told them to do."
    >
      <div className="grid gap-5 lg:grid-cols-2">
        <div className="space-y-5">
          <ConnectionCard />

          <Card>
            <CardHeader className="flex-row items-center justify-between gap-2 pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Grid3x3 className="size-4" /> Plan view
              </CardTitle>
              <div className="flex gap-1.5">
                <Badge variant={state.state === 'error' ? 'destructive' : 'secondary'}>
                  {state.state}
                </Badge>
                <Badge variant={state.magnet ? 'default' : 'outline'}>
                  magnet {state.magnet ? 'on' : 'off'}
                </Badge>
                <Badge variant="outline">{state.speed}</Badge>
              </div>
            </CardHeader>
            <CardContent>
              <GantryView
                geometry={geometry}
                x={state.x}
                y={state.y}
                magnet={state.magnet}
                homed={state.homed}
                plan={plan}
                graveyard={game?.graveyard}
              />
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Move className="size-4" /> Manual control
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <JogPad />
              <div className="space-y-1.5 border-t pt-4">
                <Label htmlFor="square">Park the head over a square</Label>
                <div className="flex gap-2">
                  <Input
                    id="square"
                    value={square}
                    onChange={(event) => setSquare(event.target.value.toLowerCase().slice(0, 2))}
                    placeholder="e4"
                    className="w-20 font-mono"
                    spellCheck={false}
                  />
                  <Button
                    variant="outline"
                    disabled={!device.connected || busy}
                    onClick={() => void gotoSquare(square)}
                  >
                    <Target /> Go
                  </Button>
                </div>
                <p className="text-xs text-muted-foreground">
                  Use this to check that the Pi's millimetres line up with the
                  squares on the plate. The head should sit dead centre.
                </p>
              </div>
            </CardContent>
          </Card>
        </div>

        <div className="space-y-5">
          <CalibrationCard />

          <SandboxCard />

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Gauge className="size-4" /> Geometry and speeds
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
                <Row label="Square pitch" value={`${geometry.square_mm} mm`} />
                <Row
                  label="a1 centre"
                  value={`${geometry.a1_center_mm[0]}, ${geometry.a1_center_mm[1]} mm`}
                />
                <Row
                  label="Travel envelope"
                  value={`${geometry.envelope_mm.x[0]}–${geometry.envelope_mm.x[1]} × ${geometry.envelope_mm.y[0]}–${geometry.envelope_mm.y[1]} mm`}
                />
                <Row label="Steps per mm" value={motion.steps_per_mm.toFixed(1)} />
                <Row
                  label="Carry speed (1×)"
                  value={`${motion.carry_mm_per_s} mm/s · ${motion.carry_steps_per_s} steps/s`}
                />
                <Row
                  label={`Travel speed (${motion.travel_multiplier}×)`}
                  value={`${motion.travel_mm_per_s} mm/s · ${motion.travel_steps_per_s} steps/s`}
                />
                <Row
                  label="Piece clearance"
                  value={`${geometry.diagonal_clearance_mm} mm on a diagonal`}
                />
                <Row label="Routing" value={routing.strategy} />
                <Row
                  label="Graveyard slots"
                  value={`${geometry.graveyard_capacity.white} + ${geometry.graveyard_capacity.black}`}
                />
              </dl>
              {geometry.unreachable_cells.length > 0 && (
                <p className="flex gap-2 rounded-lg bg-destructive/10 p-2 text-xs text-destructive">
                  <AlertTriangle className="size-4 shrink-0" />
                  These cells are outside the travel envelope, so pieces cannot
                  reach them: {geometry.unreachable_cells.join(', ')}. Widen the
                  envelope in the Pi's config, or reduce the margin ring.
                </p>
              )}
              <p className="text-xs text-muted-foreground">
                A carried piece only ever travels along the centre lines of the
                tiles, so it passes a neighbouring piece at{' '}
                {geometry.square_mm} mm on an axis and{' '}
                {(geometry.square_mm * 0.7071).toFixed(1)} mm on a diagonal —
                against a {geometry.piece_diameter_mm} mm base.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between gap-2 pb-3">
              <CardTitle className="text-sm">
                {activePlan ? 'Running now' : 'Last preview'}
              </CardTitle>
              {state.nseg > 0 && (
                <Badge variant="secondary" className="tabular">
                  segment {state.seg}/{state.nseg}
                </Badge>
              )}
            </CardHeader>
            <CardContent className="space-y-3">
              <PlanView plan={plan} progress={progress} />
              {plan && (
                <div className="space-y-1.5 border-t pt-3">
                  <p className="text-xs font-medium text-muted-foreground">
                    What goes on the wire
                  </p>
                  <SegmentStrip plan={plan} done={progress?.i ?? 0} />
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Bug className="size-4" /> Testing
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!game}
                  onClick={() => void setDryRun(!game?.dry_run)}
                >
                  Dry run {game?.dry_run ? 'on' : 'off'}
                </Button>
                {connection.simulate && (
                  <Button size="sm" variant="outline" onClick={() => void injectFault()}>
                    Fail the next move
                  </Button>
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                Dry run plans every move and advances the game without driving
                the gantry.{' '}
                {connection.simulate
                  ? 'Failing the next move makes the virtual board report a fault partway through, which should leave the position exactly as it was.'
                  : 'Fault injection is only available on the virtual board.'}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <ScrollText className="size-4" /> Log
              </CardTitle>
            </CardHeader>
            <CardContent>
              <LogFeed logs={logs} className="h-80" />
            </CardContent>
          </Card>
        </div>
      </div>
    </PageContainer>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular text-right font-medium">{value}</dd>
    </>
  )
}
