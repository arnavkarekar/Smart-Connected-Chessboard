/**
 * Sandbox: move any piece anywhere, rules off.
 *
 * For trying the mechanism out rather than playing. Drag a piece, or type two
 * squares. No legality, no turn order, no engine. Everything physical still
 * applies -- the route runs down the centre lines of the tiles, anything in
 * the way is moved aside and put back, a piece already on the destination is
 * carried to the graveyard, and the head finishes under an empty tile.
 */
import { useEffect, useRef, useState } from 'react'
import { ArrowRight, FlaskConical, Grid3x3, ParkingSquare } from 'lucide-react'
import { ChessBoard } from '@/components/chess/ChessBoard'
import { GantryView } from '@/components/board/GantryView'
import { PlanView } from '@/components/board/PlanView'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useBoard } from '@/context/BoardContext'
import { useSettings } from '@/context/SettingsContext'
import type { MoveInput } from '@/types/game'

const SQUARE = /^[a-h][1-8]$/

/** One white pawn on e2 and nothing else. */
const ONE_PAWN = '8/8/8/8/8/8/4P3/8 w - - 0 1'
const FULL_SET = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
const START = FULL_SET.split(' ')[0]

export default function Sandbox() {
  const {
    game, device, busy, snapshot, activePlan, progress,
    movePiece, parkHead, resync,
  } = useBoard()
  const { settings } = useSettings()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [lastMove, setLastMove] = useState<{ from: string; to: string } | null>(null)
  const setUp = useRef(false)

  // A fresh board gets the single pawn on its own. Only a fresh one: an
  // untouched starting position with no moves played is the one case where
  // replacing the position cannot throw away a game somebody is in the middle
  // of, and quietly wiping the board would be a nasty surprise otherwise.
  useEffect(() => {
    if (setUp.current || !game) return
    setUp.current = true
    if (game.fen.split(' ')[0] === START && game.history.length === 0) {
      void resync(ONE_PAWN)
    }
  }, [game, resync])

  const live = !!device?.connected
  const homed = !!device?.state.homed
  const ready = live && homed && !busy
  const typed = SQUARE.test(from) && SQUARE.test(to) && from !== to

  async function send(a: string, b: string) {
    const ok = await movePiece(a, b)
    if (ok) setLastMove({ from: a, to: b })
    return ok
  }

  const onBoardMove = ({ from: a, to: b }: MoveInput) => {
    if (!ready) return false
    void send(a, b)
    return true
  }

  async function sendTyped() {
    if (!typed || !ready) return
    if (await send(from, to)) {
      // Testing usually means walking one piece around, so carry on from here.
      setFrom(to)
      setTo('')
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
      <div>
        <h2 className="text-xl font-semibold">Sandbox</h2>
        <p className="text-sm text-muted-foreground">
          Move any piece to any square and watch the gantry do it. No rules, no
          turns, no engine — this is for testing the mechanism, not for playing.
        </p>
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Card>
          <CardContent className="space-y-3 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => void resync(ONE_PAWN)}
              >
                <FlaskConical /> One pawn
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => void resync(FULL_SET)}
              >
                <Grid3x3 /> Full set
              </Button>
              <p className="text-xs text-muted-foreground">
                Sets what is on the board. It does not move anything — put the
                real pieces to match.
              </p>
            </div>
            <ChessBoard
              id="sandbox-board"
              fen={game?.fen ?? 'start'}
              orientation={
                settings.defaultOrientation === 'auto' ? 'white' : settings.defaultOrientation
              }
              movable={ready ? 'free' : 'none'}
              onMove={onBoardMove}
              lastMove={lastMove}
            />
            <p className="pt-3 text-xs text-muted-foreground">
              Drag a piece, or tap it and then tap where it should go. Dropping
              one on an occupied square sends the occupant to the graveyard,
              the same as a capture.
            </p>
          </CardContent>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <FlaskConical className="size-4" /> By square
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
                    onKeyDown={(e) => { if (e.key === 'Enter') void sendTyped() }}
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
                    onKeyDown={(e) => { if (e.key === 'Enter') void sendTyped() }}
                    placeholder="e4"
                    className="w-16 font-mono"
                    spellCheck={false}
                  />
                </div>
                <Button className="mb-0.5" disabled={!typed || !ready} onClick={() => void sendTyped()}>
                  Move it
                </Button>
              </div>

              <div className="flex flex-wrap items-center gap-2 border-t pt-3">
                <Button size="sm" variant="outline" disabled={!ready} onClick={() => void parkHead()}>
                  <ParkingSquare /> Park the head
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                The head parks under an empty tile after every move anyway — it
                stays inside the board, well clear of the ends of the travel.
              </p>

              {!live && (
                <p className="text-xs text-destructive">
                  Not connected to the board.
                </p>
              )}
              {live && !homed && (
                <p className="text-xs text-destructive">
                  Set the origin on the Board page first — the gantry refuses to
                  move until it knows where it is.
                </p>
              )}
            </CardContent>
          </Card>

          {snapshot && device && (
            <Card>
              <CardContent className="p-4">
                <GantryView
                  geometry={snapshot.geometry}
                  x={device.state.x}
                  y={device.state.y}
                  magnet={device.state.magnet}
                  homed={device.state.homed}
                  plan={activePlan}
                  graveyard={game?.graveyard}
                />
              </CardContent>
            </Card>
          )}
          {activePlan && (
            <Card>
              <CardContent className="p-4">
                <PlanView plan={activePlan} progress={progress} />
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
