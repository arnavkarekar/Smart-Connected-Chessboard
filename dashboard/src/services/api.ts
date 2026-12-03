/**
 * Client for the Raspberry Pi's API.
 *
 * Every call that moves a piece can legitimately fail -- the board may be
 * disconnected, busy, or report that it did not complete the move -- so the Pi
 * answers those with 409 or 503 and a machine-readable code. `ApiError` carries
 * that through to the UI instead of flattening it to "request failed".
 */
import type {
  CalibrationWire, CornerName, CornersResult, GameWire, MoveWire, PlanWire, Snapshot,
} from '@/types/api'

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string = 'error',
    readonly detail: Record<string, unknown> = {},
  ) {
    super(message)
    this.name = 'ApiError'
  }

  /** True when the board itself refused or failed, rather than the request being bad. */
  get isBoardProblem() {
    return this.status === 503 || this.code.startsWith('E_')
  }
}

export function normaliseBase(base: string) {
  const trimmed = base.trim().replace(/\/+$/, '')
  if (!trimmed) return ''
  if (/^https?:\/\//i.test(trimmed)) return trimmed
  return `http://${trimmed}`
}

export function socketUrl(base: string) {
  const origin = normaliseBase(base) || window.location.origin
  return `${origin.replace(/^http/i, 'ws')}/ws`
}

export class BoardApi {
  constructor(private base = '') {}

  setBase(base: string) {
    this.base = normaliseBase(base)
  }

  get origin() {
    return this.base || window.location.origin
  }

  private async call<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response
    try {
      response = await fetch(`${this.base}${path}`, {
        headers: init?.body ? { 'content-type': 'application/json' } : undefined,
        ...init,
      })
    } catch (cause) {
      throw new ApiError(
        `Cannot reach the Raspberry Pi at ${this.origin}. Is the server running?`,
        0,
        'unreachable',
      )
    }
    if (response.status === 204) return undefined as T
    const text = await response.text()
    const body = text ? safeJson(text) : null
    if (!response.ok) {
      const detail = (body as { detail?: unknown })?.detail
      if (detail && typeof detail === 'object') {
        const d = detail as Record<string, unknown>
        throw new ApiError(
          String(d.message ?? response.statusText),
          response.status,
          String(d.code ?? 'error'),
          d,
        )
      }
      throw new ApiError(
        typeof detail === 'string' ? detail : response.statusText,
        response.status,
      )
    }
    return body as T
  }

  private post<T>(path: string, body?: unknown) {
    return this.call<T>(path, {
      method: 'POST',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  }

  // ------------------------------------------------------------------ state

  health() {
    return this.call<{ ok: boolean; connected: boolean; simulated: boolean }>('/api/health')
  }

  state() {
    return this.call<Snapshot>('/api/state')
  }

  // -------------------------------------------------------------- the board

  connect(body: { host?: string; port?: number; simulate?: boolean; time_scale?: number }) {
    return this.post<Snapshot>('/api/board/connect', body)
  }

  disconnect() {
    return this.post<Snapshot>('/api/board/disconnect')
  }

  home() {
    return this.post<{ result: { ok: boolean; summary: string } }>('/api/board/home')
  }

  release() {
    return this.post<unknown>('/api/board/release')
  }

  setOrigin() {
    return this.post<unknown>('/api/board/set-origin')
  }

  jog(dx: number, dy: number, speed: 'carry' | 'travel' = 'travel') {
    return this.post<unknown>('/api/board/jog', { dx, dy, speed })
  }

  gotoSquare(square: string) {
    return this.post<unknown>('/api/board/goto-square', { square })
  }

  setManual(hand_side: 'white' | 'black' | null) {
    return this.post<{ game: GameWire }>('/api/game/manual', { hand_side })
  }

  park() {
    return this.post<{ parked_on: string | null }>('/api/board/park')
  }

  movePiece(from: string, to: string) {
    return this.post<{ move: MoveWire }>('/api/game/move-piece', { from, to })
  }

  gotoPoint(x: number, y: number, speed: 'carry' | 'travel' = 'travel') {
    return this.post<unknown>('/api/board/goto', { x, y, speed })
  }

  magnet(on: boolean) {
    return this.post<unknown>('/api/board/magnet', { on })
  }

  abort() {
    return this.post<unknown>('/api/board/abort')
  }

  injectFault(after = 1) {
    return this.post<unknown>(`/api/board/fault?after=${after}`)
  }

  // ------------------------------------------------------------ calibration

  calibration() {
    return this.call<CalibrationWire>('/api/calibration')
  }

  calibrate(body: {
    a1_center_x_mm?: number
    a1_center_y_mm?: number
    piece_diameter_mm?: number
    persist?: boolean
  }) {
    return this.post<{ calibration: CalibrationWire; saved_to: string | null }>(
      '/api/calibration',
      body,
    )
  }

  calibrateCorners(body: Record<CornerName, [number, number]> & {
    apply?: boolean
    persist?: boolean
  }) {
    return this.post<CornersResult>('/api/calibration/corners', body)
  }

  // --------------------------------------------------------------- the game

  newGame(body: { white: string; black: string; level?: number; fen?: string }) {
    return this.post<Snapshot>('/api/game/new', body)
  }

  move(move: string) {
    return this.post<{ move: MoveWire }>('/api/game/move', { move })
  }

  preview(move: string) {
    return this.post<{ san: string; uci: string; plan: PlanWire }>('/api/game/preview', { move })
  }

  engineMove() {
    return this.post<{ move: MoveWire }>('/api/game/engine-move')
  }

  setLevel(level: number) {
    return this.post<unknown>('/api/game/engine', { level })
  }

  undo() {
    return this.post<{ undone: string }>('/api/game/undo')
  }

  resync(fen?: string) {
    return this.post<unknown>('/api/game/resync', { fen })
  }

  confirm(confirmed: boolean) {
    return this.post<unknown>('/api/game/confirm', { confirmed })
  }

  setDryRun(dryRun: boolean) {
    return this.post<{ dry_run: boolean }>('/api/game/dry-run', { dry_run: dryRun })
  }

  async pgn() {
    const response = await fetch(`${this.base}/api/game/pgn`)
    if (!response.ok) throw new ApiError('Could not fetch the PGN', response.status)
    return response.text()
  }
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

export const api = new BoardApi()
