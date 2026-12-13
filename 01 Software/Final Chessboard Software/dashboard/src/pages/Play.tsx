/**
 * Play against the board.
 *
 * There are no piece sensors, so every move is entered here -- drag a piece,
 * or type it -- and the Pi keeps the position. The gantry then physically makes
 * the move. Whichever side the engine has, the board moves those pieces too,
 * so both halves of the game happen on the real board.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Bot, Check, Crown, Download, Hand, Loader2, Play as PlayIcon, RotateCcw,
  Swords, Undo2, User, X,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { PageContainer } from '@/components/layout/PageContainer'
import { ChessBoard, type Movable } from '@/components/chess/ChessBoard'
import { CarriedPiece } from '@/components/chess/CarriedPiece'
import { CapturedPieces } from '@/components/chess/CapturedPieces'
import { MoveHistory } from '@/components/chess/MoveHistory'
import { GantryView } from '@/components/board/GantryView'
import { PlanView } from '@/components/board/PlanView'
import { useBoard } from '@/context/BoardContext'
import { useSettings } from '@/context/SettingsContext'
import { COLOR_NAME, capturedFromFen, chessFromFen, findKingInCheck } from '@/lib/chess'
import { cn } from '@/lib/utils'
import type { MoveInput, PieceColor } from '@/types/game'
import type { Controller } from '@/types/api'

const STATUS_TEXT: Record<string, string> = {
  checkmate: 'Checkmate',
  stalemate: 'Stalemate — draw',
  draw: 'Draw',
  check: 'Check',
  in_progress: '',
}

export default function Play() {
  const {
    game, device, snapshot, play, preview, previewPlan, clearPreview, activePlan,
    progress, engineMove, newGame, undo, confirmPrompt, downloadPgn, chess,
    history, busy, status, setLevel, setManual,
  } = useBoard()
  const { settings, update } = useSettings()
  const [typed, setTyped] = useState('')
  const [pending, setPending] = useState<string | null>(null)

  /** The squares of a staged move, for the board to show it on. */
  const pendingSquares = pending
    ? { from: pending.slice(0, 2), to: pending.slice(2, 4) }
    : null

  /**
   * What the board draws.
   *
   * A staged move is shown as already made, so the piece stays where you put
   * it down instead of springing back to where it came from while you decide.
   * Rejecting it drops this and the real position reappears -- which is the
   * piece going back -- and the move itself is still not played until the
   * board says it moved the real one.
   */
  const shownFen = useMemo(() => {
    const real = game?.fen ?? 'start'
    if (!pending || !game) return real
    try {
      const board = chessFromFen(game.fen)
      board.move({
        from: pending.slice(0, 2),
        to: pending.slice(2, 4),
        promotion: pending.slice(4) || undefined,
      })
      return board.fen()
    } catch {
      return real
    }
  }, [pending, game])
  const autoRef = useRef<string | null>(null)

  const orientation =
    settings.defaultOrientation === 'auto' ? 'white' : settings.defaultOrientation

  // Let the engine take its turn on its own, once per position.
  //
  // engineMove is rebuilt whenever a snapshot arrives -- which is every second,
  // because the board heartbeats -- so it must not be an effect dependency or
  // the timer below would be cancelled before it ever fires.
  const engineMoveRef = useRef(engineMove)
  engineMoveRef.current = engineMove

  useEffect(() => {
    if (!settings.autoEngine || !game?.awaiting_engine || busy) return
    if (autoRef.current === game.fen) return
    autoRef.current = game.fen
    const timer = window.setTimeout(() => void engineMoveRef.current(), 400)
    return () => window.clearTimeout(timer)
  }, [settings.autoEngine, game?.awaiting_engine, game?.fen, busy])

  useEffect(() => {
    setPending(null)
    setTyped('')
  }, [game?.fen])

  const captured = useMemo(
    () => capturedFromFen(game?.fen ?? ''),
    [game?.fen],
  )

  const turn: PieceColor = game?.side_to_move === 'black' ? 'b' : 'w'
  const humanSide: PieceColor | 'both' | 'none' = useMemo(() => {
    if (!game) return 'none'
    const { white, black } = game.controllers
    if (white === 'human' && black === 'human') return 'both'
    if (white === 'human') return 'w'
    if (black === 'human') return 'b'
    return 'none'
  }, [game?.controllers.white, game?.controllers.black])

  const finished = ['checkmate', 'stalemate', 'draw'].includes(game?.status ?? '')
  const canMove =
    !!game && !busy && !finished && status === 'live' &&
    (humanSide === 'both' || humanSide === turn)

  const movable: Movable = canMove ? (humanSide === 'both' ? 'both' : humanSide) : 'none'

  /** Send a move, or stage it for confirmation first. */
  const submit = async (text: string) => {
    if (settings.confirmMoves) {
      setPending(text)
      await preview(text)
      return
    }
    await play(text)
  }

  const onBoardMove = (move: MoveInput) => {
    const text = `${move.from}${move.to}${move.promotion ?? ''}`
    void submit(text)
    // Staged moves are drawn where you dropped the piece, so let it stay
    // there. Without confirmation the position is the Pi's to change, so the
    // piece goes back until the board reports it really moved.
    return settings.confirmMoves
  }

  const lastMove = history.length
    ? { from: history[history.length - 1].from, to: history[history.length - 1].to }
    : null

  const statusLine = (() => {
    if (status !== 'live') return 'Not connected to the Raspberry Pi.'
    if (!game) return 'Loading…'
    if (finished) {
      if (game.status === 'checkmate') {
        return `Checkmate — ${COLOR_NAME[turn === 'w' ? 'b' : 'w']} wins`
      }
      return STATUS_TEXT[game.status] ?? game.status
    }
    if (game.busy) return `Board is moving${activePlan ? `: ${activePlan.san}` : ''}…`
    if (game.pending_prompt) return 'Waiting for you to do something by hand'
    const check = game.in_check ? 'Check! ' : ''
    const controller = game.controllers[turn === 'w' ? 'white' : 'black']
    if (controller === 'engine') return `${check}Engine to move`
    return `${check}${COLOR_NAME[turn]} to move — enter it`
  })()

  const panel = (color: PieceColor) => {
    const controller: Controller | undefined =
      game?.controllers[color === 'w' ? 'white' : 'black']
    return (
      <div className="flex items-center gap-2 rounded-lg border bg-card px-3 py-2">
        <span
          className={cn(
            'grid size-8 place-items-center rounded-md',
            controller === 'engine' ? 'bg-accent text-accent-foreground' : 'bg-muted',
          )}
        >
          {controller === 'engine' ? <Bot className="size-4" /> : <User className="size-4" />}
        </span>
        <div className="min-w-0">
          <p className="truncate text-sm font-medium">
            {COLOR_NAME[color]}
            <span className="ml-1.5 text-xs font-normal text-muted-foreground">
              {controller === 'engine'
                ? `engine · level ${game?.engine.level ?? '?'}`
                : 'you'}
            </span>
          </p>
          <CapturedPieces
            pieces={color === 'w' ? captured.lostByWhite : captured.lostByBlack}
            capturedColor={color}
            advantage={color === 'w' ? -captured.materialDiff : captured.materialDiff}
          />
        </div>
        {!finished && turn === color && (
          <span className="ml-auto size-2 shrink-0 animate-pulse rounded-full bg-primary" />
        )}
      </div>
    )
  }

  const topColor: PieceColor = orientation === 'white' ? 'b' : 'w'
  const bottomColor: PieceColor = topColor === 'w' ? 'b' : 'w'

  return (
    <PageContainer className="max-w-[1500px]">
      {/*
        Anything waiting on you goes here, pinned to the top of the page and
        above everything else. Both kinds of waiting end up in the same place:
        a move you staged, and the board asking you to do something by hand.
        Buried further down they are easy to miss, and missing one is not a
        small thing -- while the board waits on a prompt it holds the game, so
        every move you try afterwards is refused until you answer it.
      */}
      {(game?.pending_prompt || pending) && (
        <div className="sticky top-14 z-30 -mx-4 mb-4 px-4 md:-mx-6 md:px-6">
          {game?.pending_prompt ? (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-warning bg-warning/10 p-3 shadow-lg backdrop-blur">
              <Hand className="size-5 shrink-0 text-warning" />
              <p className="min-w-0 flex-1 text-sm font-medium">
                {game.pending_prompt}
              </p>
              <Button size="sm" onClick={() => void confirmPrompt(true)}>
                <Check /> Done
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => void confirmPrompt(false)}
              >
                <X /> Cancel the move
              </Button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-primary/50 bg-primary/10 p-3 shadow-lg backdrop-blur">
              <span className="text-sm font-medium">
                Play <strong className="font-mono">{previewPlan?.san ?? pending}</strong>?
              </span>
              {previewPlan && (
                <span className="text-xs text-muted-foreground">
                  {previewPlan.steps.length} step
                  {previewPlan.steps.length === 1 ? '' : 's'} · ~
                  {Math.round(previewPlan.estimated_seconds)}s
                </span>
              )}
              <div className="ml-auto flex gap-2">
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={async () => {
                    const text = pending!
                    setPending(null)
                    await play(text)
                  }}
                >
                  <Check /> Confirm
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    // The staged position disappears with it, so the piece
                    // goes back to where it started.
                    setPending(null)
                    clearPreview()
                  }}
                >
                  <X /> Put it back
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_400px]">
        <div className="space-y-4">
          <div className="mx-auto flex w-full max-w-[min(100%,36rem)] flex-col gap-2.5">
            {panel(topColor)}
            <div className="relative">
              <ChessBoard
                id="live-board"
                fen={shownFen}
                orientation={orientation}
                movable={movable}
                onMove={onBoardMove}
                lastMove={lastMove}
                pendingMove={pendingSquares}
                checkSquare={game?.in_check ? findKingInCheck(chess) : null}
              />
              {device && snapshot && (
                <CarriedPiece
                  device={device}
                  geometry={snapshot.geometry}
                  plan={activePlan}
                  fen={game?.fen ?? 'start'}
                  orientation={orientation}
                  segment={progress?.i ?? null}
                />
              )}
              {game?.busy && (
                <div className="pointer-events-none absolute inset-x-0 bottom-0 flex justify-center p-2">
                  <span className="flex items-center gap-2 rounded-lg bg-card/95 px-3 py-1.5 text-xs font-medium shadow-lg ring-1 ring-border">
                    <Loader2 className="size-3.5 animate-spin" />
                    {activePlan ? `Moving: ${activePlan.san}` : 'Board is moving'}
                    {progress && ` · ${progress.i + 1}/${progress.n}`}
                  </span>
                </div>
              )}
            </div>
            {panel(bottomColor)}
          </div>

          <p
            className={cn(
              'text-center text-sm font-medium',
              finished && 'text-primary',
              game?.in_check && !finished && 'text-destructive',
            )}
            aria-live="polite"
          >
            {statusLine}
          </p>


          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm">Enter a move</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <form
                className="flex gap-2"
                onSubmit={(event) => {
                  event.preventDefault()
                  if (typed.trim()) void submit(typed.trim())
                }}
              >
                <Input
                  value={typed}
                  onChange={(event) => setTyped(event.target.value)}
                  placeholder="e4, Nf3, O-O, g1f3, e7e8q"
                  aria-label="Move"
                  autoComplete="off"
                  spellCheck={false}
                  className="font-mono"
                  disabled={!canMove}
                />
                <Button type="submit" disabled={!canMove || !typed.trim()}>
                  <PlayIcon /> Play
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  disabled={!game || !typed.trim() || busy}
                  onClick={() => void preview(typed.trim())}
                >
                  Preview
                </Button>
              </form>
              <p className="text-xs text-muted-foreground">
                Drag a piece on the board or type the move. Nothing changes here
                until the board reports that the pieces actually moved.
              </p>

            </CardContent>
          </Card>
        </div>

        <aside className="space-y-4">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Swords className="size-4" /> Game
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <SideSelect color="white" />
                <SideSelect color="black" />
              </div>

              <div className="space-y-2 border-t pt-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium">Manual mode</span>
                  {game?.hand_side && (
                    <Badge variant="warning">you move {game.hand_side}</Badge>
                  )}
                </div>
                <div className="flex gap-1.5">
                  {([null, 'white', 'black'] as const).map((side) => (
                    <Button
                      key={side ?? 'off'}
                      size="sm"
                      variant={(game?.hand_side ?? null) === side ? 'default' : 'outline'}
                      className="flex-1"
                      disabled={busy}
                      onClick={() => void setManual(side)}
                    >
                      {side === null ? 'Off' : `You move ${side}`}
                    </Button>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">
                  The gantry plays one side and leaves the other to you. It
                  never touches your pieces — it will not carry them, will not
                  take them off for a capture, and routes around them instead
                  of passing underneath, because their magnets would drag them.
                  A capture asks you to lift the piece off yourself.
                </p>
              </div>
              <div className="space-y-1.5">
                <Label>Engine level</Label>
                <Select
                  value={String(game?.engine.level ?? 3)}
                  onValueChange={(value) => void setLevel(Number(value))}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {[1, 2, 3, 4, 5].map((level) => (
                      <SelectItem key={level} value={String(level)}>
                        Level {level}
                        {level === 1 ? ' — loose' : level === 5 ? ' — slowest' : ''}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <p className="text-xs text-muted-foreground">
                  {game?.engine.backend === 'stockfish'
                    ? 'Using the stockfish found on this Pi.'
                    : `Built-in search, depth ${game?.engine.depth ?? '?'}.`}
                </p>
              </div>
              <div className="flex flex-wrap gap-2 border-t pt-3">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() =>
                    void newGame({
                      white: game?.controllers.white ?? 'human',
                      black: game?.controllers.black ?? 'engine',
                    })
                  }
                >
                  <RotateCcw /> New game
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy || !game?.history.length}
                  onClick={() => void undo()}
                >
                  <Undo2 /> Take back
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!game?.history.length}
                  onClick={() => void downloadPgn()}
                >
                  <Download /> PGN
                </Button>
                {!settings.autoEngine && game?.awaiting_engine && (
                  <Button size="sm" disabled={busy} onClick={() => void engineMove()}>
                    <Bot /> Engine move
                  </Button>
                )}
              </div>
              <label className="flex items-center justify-between gap-2 text-sm">
                <span>Engine moves on its own</span>
                <input
                  type="checkbox"
                  checked={settings.autoEngine}
                  onChange={(event) => update('autoEngine', event.target.checked)}
                  className="size-4 accent-[var(--color-primary)]"
                />
              </label>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm">Moves</CardTitle>
            </CardHeader>
            <CardContent>
              <MoveHistory
                history={history}
                displayedPly={history.length}
                onSelect={() => {}}
                className="h-48"
                emptyLabel="No moves yet"
              />
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between gap-2 pb-3">
              <CardTitle className="text-sm">
                {activePlan ? 'Running' : previewPlan ? 'Preview' : 'Plan'}
              </CardTitle>
              {game?.last_result && !activePlan && (
                <Badge variant={game.last_result.ok ? 'success' : 'destructive'}>
                  {game.last_result.ok ? 'last move ok' : game.last_result.code ?? 'failed'}
                </Badge>
              )}
            </CardHeader>
            <CardContent>
              <PlanView plan={activePlan ?? previewPlan} progress={progress} />
            </CardContent>
          </Card>

          {snapshot && device && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Crown className="size-4" /> Gantry
                </CardTitle>
              </CardHeader>
              <CardContent>
                <GantryView
                  geometry={snapshot.geometry}
                  x={device.state.x}
                  y={device.state.y}
                  magnet={device.state.magnet}
                  homed={device.state.homed}
                  plan={activePlan ?? previewPlan}
                  graveyard={game?.graveyard}
                />
              </CardContent>
            </Card>
          )}
        </aside>
      </div>
    </PageContainer>
  )
}

/** Who plays this colour. The board physically moves the pieces either way. */
function SideSelect({ color }: { color: 'white' | 'black' }) {
  const { game, newGame, busy } = useBoard()
  const current = game?.controllers[color] ?? (color === 'white' ? 'human' : 'engine')
  return (
    <div className="space-y-1.5">
      <Label className="capitalize">{color}</Label>
      <Select
        value={current}
        disabled={busy}
        onValueChange={(value) =>
          void newGame({
            white: color === 'white' ? value : (game?.controllers.white ?? 'human'),
            black: color === 'black' ? value : (game?.controllers.black ?? 'engine'),
          })
        }
      >
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="human">You</SelectItem>
          <SelectItem value="engine">Engine</SelectItem>
        </SelectContent>
      </Select>
    </div>
  )
}
