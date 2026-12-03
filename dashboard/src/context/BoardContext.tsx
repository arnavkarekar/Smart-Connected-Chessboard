/**
 * The one place that talks to the Pi.
 *
 * Holds the latest snapshot, keeps it current over a WebSocket, and exposes the
 * handful of actions the pages need. The Pi owns the position; this context
 * also keeps a chess.js replay of the move list so the board can highlight
 * legal moves and accept drag and drop without asking the Pi about every hover.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { toast } from 'sonner'
import { Chess, replay, type Move } from '@/lib/chess'
import { ApiError, api, socketUrl } from '@/services/api'
import { useSettings } from './SettingsContext'
import type {
  CornerName,
  CornersResult,
  DeviceWire,
  GameWire,
  LogWire,
  PlanWire,
  ServerEvent,
  Snapshot,
} from '@/types/api'

export type LinkStatus = 'connecting' | 'live' | 'offline'

interface LiveProgress {
  uid: string | null
  i: number
  n: number
  x: number
  y: number
}

interface BoardContextValue {
  /** Null until the first snapshot arrives. */
  snapshot: Snapshot | null
  game: GameWire | null
  device: DeviceWire | null
  logs: LogWire[]
  /** How this browser's link to the Pi is doing (not the Pi's link to the board). */
  status: LinkStatus
  error: string | null
  /** The plan currently running, or the last one previewed. */
  activePlan: PlanWire | null
  previewPlan: PlanWire | null
  progress: LiveProgress | null
  /** chess.js state replayed from the Pi's move list. */
  chess: Chess
  history: Move[]
  busy: boolean

  refresh: () => Promise<void>
  play: (move: string) => Promise<boolean>
  preview: (move: string) => Promise<PlanWire | null>
  clearPreview: () => void
  engineMove: () => Promise<void>
  newGame: (body: { white: string; black: string; level?: number }) => Promise<void>
  undo: () => Promise<void>
  resync: (fen?: string) => Promise<void>
  confirmPrompt: (confirmed: boolean) => Promise<void>
  connectBoard: (body: { host?: string; port?: number; simulate?: boolean; time_scale?: number }) => Promise<void>
  disconnectBoard: () => Promise<void>
  home: () => Promise<void>
  releaseMotors: () => Promise<void>
  setOrigin: () => Promise<void>
  jog: (dx: number, dy: number) => Promise<void>
  gotoSquare: (square: string) => Promise<void>
  gotoPoint: (x: number, y: number) => Promise<void>
  parkHead: () => Promise<void>
  setManual: (side: 'white' | 'black' | null) => Promise<void>
  movePiece: (from: string, to: string) => Promise<boolean>
  calibrate: (body: {
    a1_center_x_mm?: number
    a1_center_y_mm?: number
    square_mm?: number
    piece_diameter_mm?: number
    persist?: boolean
  }) => Promise<boolean>
  calibrateCorners: (
    corners: Record<CornerName, [number, number]>,
  ) => Promise<CornersResult | undefined>
  magnet: (on: boolean) => Promise<void>
  abort: () => Promise<void>
  setDryRun: (value: boolean) => Promise<void>
  setLevel: (level: number) => Promise<void>
  injectFault: () => Promise<void>
  downloadPgn: () => Promise<void>
}

const BoardContext = createContext<BoardContextValue | null>(null)

/** Turn an error of any shape into something worth showing a person. */
function describe(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return String(error)
}

export function BoardProvider({ children }: { children: ReactNode }) {
  const { settings } = useSettings()
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [logs, setLogs] = useState<LogWire[]>([])
  const [status, setStatus] = useState<LinkStatus>('connecting')
  const [error, setError] = useState<string | null>(null)
  const [activePlan, setActivePlan] = useState<PlanWire | null>(null)
  const [previewPlan, setPreviewPlan] = useState<PlanWire | null>(null)
  const [progress, setProgress] = useState<LiveProgress | null>(null)
  const [busy, setBusy] = useState(false)

  const socketRef = useRef<WebSocket | null>(null)
  const retryRef = useRef<number | null>(null)
  const closedRef = useRef(false)

  useEffect(() => {
    api.setBase(settings.apiBase)
  }, [settings.apiBase])

  const applyGame = useCallback((game: GameWire) => {
    setSnapshot((prev) => (prev ? { ...prev, game } : prev))
  }, [])

  const applyDevice = useCallback((device: DeviceWire) => {
    setSnapshot((prev) => (prev ? { ...prev, device } : prev))
  }, [])

  const handleEvent = useCallback(
    (event: ServerEvent) => {
      switch (event.type) {
        case 'snapshot':
          setSnapshot(event)
          setLogs(event.logs)
          setActivePlan(event.game.current_plan)
          break
        case 'state':
          applyGame(event.state)
          break
        case 'device':
          applyDevice(event.device)
          break
        case 'log':
          setLogs((prev) => [...prev.slice(-299), event.entry])
          break
        case 'plan':
          setActivePlan(event.plan)
          setPreviewPlan(null)
          setProgress({ uid: event.plan.uid, i: 0, n: event.plan.segment_count, x: 0, y: 0 })
          break
        case 'progress':
          setProgress({ uid: event.uid, i: event.i, n: event.n, x: event.x, y: event.y })
          break
        case 'move':
          applyGame(event.state)
          setActivePlan(null)
          setProgress(null)
          break
        case 'engine':
          toast.message(`Engine plays ${event.engine.san}`, {
            description: `depth ${event.engine.depth} · ${event.engine.seconds.toFixed(2)}s · ${event.engine.source}`,
          })
          break
        case 'prompt':
          if (event.prompt) toast.warning('The board needs you', { description: event.prompt, duration: 30_000 })
          break
        case 'error':
          toast.error(event.error)
          break
      }
    },
    [applyDevice, applyGame],
  )

  // --- the socket --------------------------------------------------------

  const openSocket = useCallback(() => {
    if (closedRef.current) return
    let socket: WebSocket
    try {
      socket = new WebSocket(socketUrl(settings.apiBase))
    } catch (cause) {
      setStatus('offline')
      setError(describe(cause))
      return
    }
    socketRef.current = socket

    socket.onopen = () => {
      setStatus('live')
      setError(null)
    }
    socket.onmessage = (message) => {
      try {
        handleEvent(JSON.parse(message.data as string) as ServerEvent)
      } catch {
        // A malformed frame is not worth tearing the page down over.
      }
    }
    socket.onclose = () => {
      socketRef.current = null
      if (closedRef.current) return
      setStatus('offline')
      // The Pi may just be restarting; keep trying, quietly.
      retryRef.current = window.setTimeout(openSocket, 2000)
    }
    socket.onerror = () => {
      setError(`No answer from the Raspberry Pi at ${api.origin}.`)
    }
  }, [handleEvent, settings.apiBase])

  useEffect(() => {
    closedRef.current = false
    setStatus('connecting')
    openSocket()
    return () => {
      closedRef.current = true
      if (retryRef.current) window.clearTimeout(retryRef.current)
      socketRef.current?.close()
      socketRef.current = null
    }
  }, [openSocket])

  // --- actions -----------------------------------------------------------

  const refresh = useCallback(async () => {
    try {
      const next = await api.state()
      setSnapshot(next)
      setLogs(next.logs)
      setError(null)
    } catch (cause) {
      setError(describe(cause))
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  /** Wrap an action so failures surface as a toast rather than a dead button. */
  const guard = useCallback(
    async <T,>(label: string, action: () => Promise<T>): Promise<T | undefined> => {
      setBusy(true)
      try {
        return await action()
      } catch (cause) {
        const message = describe(cause)
        setError(message)
        toast.error(label, { description: message, duration: 8000 })
        return undefined
      } finally {
        setBusy(false)
      }
    },
    [],
  )

  const play = useCallback(
    async (move: string) => {
      const result = await guard('That move did not happen', async () => {
        const body = await api.move(move)
        toast.success(`${body.move.san} played`, { description: body.move.result.summary })
        return body
      })
      if (result) setPreviewPlan(null)
      return !!result
    },
    [guard],
  )

  const preview = useCallback(
    async (move: string) => {
      const body = await guard('Cannot plan that move', () => api.preview(move))
      if (!body) return null
      setPreviewPlan(body.plan)
      return body.plan
    },
    [guard],
  )

  const value = useMemo<BoardContextValue>(() => {
    const game = snapshot?.game ?? null
    const sans = game?.history.map((m) => m.san) ?? []
    const { chess, history } = replay(sans)

    return {
      snapshot,
      game,
      device: snapshot?.device ?? null,
      logs,
      status,
      error,
      activePlan,
      previewPlan,
      progress,
      chess,
      history,
      busy: busy || !!game?.busy,

      refresh,
      play,
      preview,
      clearPreview: () => setPreviewPlan(null),
      engineMove: async () => {
        await guard('The engine could not move', () => api.engineMove())
      },
      newGame: async (body) => {
        const next = await guard('Could not start a game', () => api.newGame(body))
        if (next) {
          setSnapshot(next)
          setActivePlan(null)
          setPreviewPlan(null)
          toast.success('New game')
        }
      },
      undo: async () => {
        const body = await guard('Could not take that back', () => api.undo())
        if (body) toast.success(`Took back ${body.undone}`)
      },
      resync: async (fen) => {
        await guard('Could not resync', () => api.resync(fen))
        await refresh()
      },
      confirmPrompt: async (confirmed) => {
        await guard('Could not confirm', () => api.confirm(confirmed))
      },
      connectBoard: async (body) => {
        const next = await guard('Could not connect to the board', () => api.connect(body))
        if (next) {
          setSnapshot(next)
          setLogs(next.logs)
          toast.success(next.connection.simulate ? 'Virtual board connected' : 'Board connected')
        }
      },
      disconnectBoard: async () => {
        const next = await guard('Could not disconnect', () => api.disconnect())
        if (next) setSnapshot(next)
      },
      home: async () => {
        const body = await guard('Homing failed', () => api.home())
        if (body) toast.success('Homing', { description: body.result.summary })
      },
      releaseMotors: async () => {
        await guard('Could not release the motors', () => api.release())
        toast.message('Motors released', {
          description: 'The head can be pushed by hand.',
        })
      },
      setOrigin: async () => {
        await guard('Could not set the origin', () => api.setOrigin())
        toast.success('Origin set', { description: 'This spot is now a1.' })
      },
      jog: async (dx, dy) => {
        await guard('Jog refused', () => api.jog(dx, dy))
      },
      gotoSquare: async (square) => {
        await guard('Could not move there', () => api.gotoSquare(square))
      },
      gotoPoint: async (x, y) => {
        await guard('Could not move there', () => api.gotoPoint(x, y))
      },
      setManual: async (side) => {
        const body = await guard('Could not change manual mode',
          () => api.setManual(side))
        if (!body) return
        toast.success(
          side
            ? `Manual mode: you move ${side}`
            : 'Manual mode off — the gantry moves both sides',
        )
        await refresh()
      },
      parkHead: async () => {
        const body = await guard('Could not park the head', () => api.park())
        if (body?.parked_on) {
          toast.success(`Head parked on ${body.parked_on}`)
        }
      },
      movePiece: async (from, to) => {
        const body = await guard('That piece did not move',
          () => api.movePiece(from, to))
        if (!body) return false
        toast.success(`${from} → ${to}`, {
          description: body.move.result.summary,
        })
        await refresh()
        return true
      },
      calibrateCorners: async (corners) => {
        const result = await guard('Could not calibrate from those corners',
          () => api.calibrateCorners(corners))
        if (!result) return undefined
        for (const text of result.warnings) {
          toast.warning('Worth knowing', { description: text, duration: 12000 })
        }
        toast.success('Calibrated from four corners', {
          description:
            `a1 at ${result.fit.a1_center_x_mm}, ${result.fit.a1_center_y_mm} mm · ` +
            `pitch ${result.fit.square_mm} mm`,
        })
        await refresh()
        return result
      },
      calibrate: async (body) => {
        const result = await guard('Could not calibrate', () => api.calibrate(body))
        if (!result) return false
        const { calibration, saved_to } = result
        if (calibration.diagonal_clearance_mm <= 0) {
          toast.warning(
            `Diagonal clearance is ${calibration.diagonal_clearance_mm} mm`,
            {
              description:
                'A carried piece will foul the pieces on neighbouring squares. ' +
                'Measure a base again, or widen the square pitch.',
              duration: 10000,
            },
          )
        }
        // The snapshot the Pi broadcasts carries the new geometry, but refresh
        // anyway so a lost socket cannot leave stale numbers on screen.
        await refresh()
        if (!saved_to) toast.message('Applied, not saved')
        return true
      },
      magnet: async (on) => {
        await guard('Could not switch the magnet', () => api.magnet(on))
      },
      abort: async () => {
        await guard('Could not abort', () => api.abort())
        toast.warning('Abort sent')
      },
      setDryRun: async (dryRun) => {
        const body = await guard('Could not change dry run', () => api.setDryRun(dryRun))
        if (body) {
          toast.message(body.dry_run ? 'Dry run on' : 'Dry run off', {
            description: body.dry_run
              ? 'Moves are planned and the game advances, but the gantry stays put.'
              : 'Moves will drive the gantry again.',
          })
          await refresh()
        }
      },
      setLevel: async (level) => {
        await guard('Could not change the level', () => api.setLevel(level))
        await refresh()
      },
      injectFault: async () => {
        await guard('Could not inject a fault', () => api.injectFault(1))
        toast.message('The virtual board will fail the next move', {
          description: 'Use it to check that a failed move leaves the position alone.',
        })
      },
      downloadPgn: async () => {
        const text = await guard('Could not fetch the PGN', () => api.pgn())
        if (text === undefined) return
        const blob = new Blob([text], { type: 'application/x-chess-pgn;charset=utf-8' })
        const url = URL.createObjectURL(blob)
        const anchor = document.createElement('a')
        anchor.href = url
        anchor.download = `chessboard-${new Date().toISOString().slice(0, 10)}.pgn`
        document.body.appendChild(anchor)
        anchor.click()
        anchor.remove()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      },
    }
  }, [
    snapshot, logs, status, error, activePlan, previewPlan, progress, busy,
    refresh, play, preview, guard,
  ])

  return <BoardContext.Provider value={value}>{children}</BoardContext.Provider>
}

export function useBoard() {
  const ctx = useContext(BoardContext)
  if (!ctx) throw new Error('useBoard must be used within BoardProvider')
  return ctx
}

/** Convenience: the engine's turn is pending and nothing is running. */
export function useEngineTurn() {
  const { game, busy } = useBoard()
  return !!game?.awaiting_engine && !busy
}
