/** Manual gantry control: jog by a chosen step, home, set origin, magnet, stop. */
import { useState } from 'react'
import {
  ArrowDown, ArrowDownLeft, ArrowDownRight, ArrowLeft, ArrowRight, ArrowUp,
  ArrowUpLeft, ArrowUpRight, Crosshair, Home, Magnet, OctagonX,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Tooltip } from '@/components/ui/tooltip'
import { useBoard } from '@/context/BoardContext'
import { cn } from '@/lib/utils'

const STEPS = [1, 5, 10, 40]

export function JogPad({ className }: { className?: string }) {
  const { jog, home, setOrigin, magnet, abort, device, busy } = useBoard()
  const [step, setStep] = useState(40)
  const live = !!device?.connected
  const magnetOn = !!device?.state.magnet
  const homingSupported = device?.info?.homing !== false

  const cell = (dx: number, dy: number, icon: React.ReactNode, label: string) => (
    <Button
      variant="outline"
      size="icon"
      aria-label={label}
      disabled={!live || busy}
      onClick={() => void jog(dx * step, dy * step)}
    >
      {icon}
    </Button>
  )

  return (
    <div className={cn('space-y-4', className)}>
      <div>
        <Label className="mb-1.5 block">Jog step</Label>
        <div className="flex gap-1">
          {STEPS.map((value) => (
            <Button
              key={value}
              size="sm"
              variant={step === value ? 'default' : 'outline'}
              onClick={() => setStep(value)}
              className="tabular flex-1"
            >
              {value} mm
            </Button>
          ))}
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          40 mm is one square. Jogs run at travel speed with the magnet off.
        </p>
      </div>

      <div className="grid w-fit grid-cols-3 gap-1.5">
        {cell(-1, 1, <ArrowUpLeft />, 'Jog up and left')}
        {cell(0, 1, <ArrowUp />, 'Jog up')}
        {cell(1, 1, <ArrowUpRight />, 'Jog up and right')}
        {cell(-1, 0, <ArrowLeft />, 'Jog left')}
        <Tooltip content="Call this position the origin">
          <Button
            variant="secondary"
            size="icon"
            aria-label="Set origin here"
            disabled={!live || busy}
            onClick={() => void setOrigin()}
          >
            <Crosshair />
          </Button>
        </Tooltip>
        {cell(1, 0, <ArrowRight />, 'Jog right')}
        {cell(-1, -1, <ArrowDownLeft />, 'Jog down and left')}
        {cell(0, -1, <ArrowDown />, 'Jog down')}
        {cell(1, -1, <ArrowDownRight />, 'Jog down and right')}
      </div>

      <div className="flex flex-wrap gap-2">
        <Tooltip
          content={
            homingSupported
              ? 'Drive to the endstops and zero'
              : 'Homing is off in the firmware: park the head in the home corner and set the origin'
          }
        >
          <Button
            variant="outline"
            size="sm"
            disabled={!live || busy || !homingSupported}
            onClick={() => void home()}
          >
            <Home /> Home
          </Button>
        </Tooltip>
        <Button
          variant={magnetOn ? 'default' : 'outline'}
          size="sm"
          disabled={!live || busy}
          onClick={() => void magnet(!magnetOn)}
        >
          <Magnet /> Magnet {magnetOn ? 'on' : 'off'}
        </Button>
        <Button
          variant="destructive"
          size="sm"
          disabled={!live}
          onClick={() => void abort()}
          className="ml-auto"
        >
          <OctagonX /> Stop
        </Button>
      </div>
    </div>
  )
}
