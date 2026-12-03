/**
 * Sandbox: move any piece to any square, rules ignored.
 *
 * For trying the mechanism out rather than playing. Everything physical still
 * applies -- the route runs down the centre lines of the tiles, whatever is in
 * the way is parked and put back afterwards, and a piece already standing on
 * the destination is carried to the graveyard first -- so what you see here is
 * exactly what a real move does, without needing a legal game to get into the
 * position you want to test.
 */
import { useState } from 'react'
import { ArrowRight, FlaskConical, ParkingSquare } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useBoard } from '@/context/BoardContext'

const SQUARE = /^[a-h][1-8]$/

export function SandboxCard() {
  const { device, busy, movePiece, parkHead } = useBoard()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')

  const valid = SQUARE.test(from) && SQUARE.test(to) && from !== to
  const live = !!device?.connected
  const homed = !!device?.state.homed

  async function go() {
    if (!valid) return
    if (await movePiece(from, to)) {
      // Keep the destination as the next starting point: testing usually
      // means walking one piece around the board.
      setFrom(to)
      setTo('')
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-sm">
          <FlaskConical className="size-4" /> Sandbox
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-end gap-2">
          <div className="space-y-1.5">
            <Label htmlFor="sandbox-from" className="text-xs">From</Label>
            <Input
              id="sandbox-from"
              value={from}
              onChange={(e) => setFrom(e.target.value.toLowerCase().slice(0, 2))}
              onKeyDown={(e) => { if (e.key === 'Enter') void go() }}
              placeholder="e2"
              className="w-16 font-mono"
              spellCheck={false}
            />
          </div>
          <ArrowRight className="mb-2.5 size-4 shrink-0 text-muted-foreground" />
          <div className="space-y-1.5">
            <Label htmlFor="sandbox-to" className="text-xs">To</Label>
            <Input
              id="sandbox-to"
              value={to}
              onChange={(e) => setTo(e.target.value.toLowerCase().slice(0, 2))}
              onKeyDown={(e) => { if (e.key === 'Enter') void go() }}
              placeholder="e4"
              className="w-16 font-mono"
              spellCheck={false}
            />
          </div>
          <Button
            className="mb-0.5"
            disabled={!valid || busy || !live || !homed}
            onClick={() => void go()}
          >
            Move it
          </Button>
        </div>

        <p className="text-xs text-muted-foreground">
          Any piece, any square, either colour, as many times in a row as you
          like. The path still avoids every other piece, and anything standing
          in the way is moved aside and put back. A piece already on the
          destination goes to the graveyard, the same as a capture.
        </p>

        <div className="flex items-center gap-2 border-t pt-3">
          <Button
            size="sm"
            variant="outline"
            disabled={busy || !live || !homed}
            onClick={() => void parkHead()}
          >
            <ParkingSquare /> Park the head
          </Button>
          <p className="text-xs text-muted-foreground">
            Sends it to a free cell off the board. It does this after every
            move anyway.
          </p>
        </div>

        {!homed && live && (
          <p className="text-xs text-destructive">
            Set the origin first — the board refuses to move until it knows
            where it is.
          </p>
        )}
      </CardContent>
    </Card>
  )
}
