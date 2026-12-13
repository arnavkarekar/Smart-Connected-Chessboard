/**
 * The shapes the Raspberry Pi sends. These mirror the `*_wire()` methods in
 * pi/chessboard/session.py and pi/chessboard/planner.py.
 */

export type Controller = 'human' | 'engine'
export type SpeedClass = 'carry' | 'travel'
export type MachineState = 'idle' | 'moving' | 'homing' | 'error' | 'offline'
export type StepKind = 'transfer' | 'park' | 'restore' | 'capture' | 'spawn' | 'manual'
export type LogLevel = 'info' | 'success' | 'warning' | 'error'

export interface SegmentWire {
  t: 'move' | 'grab' | 'release' | 'dwell'
  x?: number
  y?: number
  s?: SpeedClass
  ms?: number
  rx?: number
  ry?: number
}

export interface PlanStepWire {
  kind: StepKind
  label: string
  from: string | null
  to: string | null
  /** Cell labels the carried piece passes through, e.g. ["g1","g2","f3"]. */
  route: string[]
  segments: SegmentWire[]
  prompt: string | null
}

export interface PlanWire {
  uid: string
  san: string
  label: string
  steps: PlanStepWire[]
  notes: string[]
  estimated_seconds: number
  carry_mm: number
  travel_mm: number
  needs_operator: boolean
  segment_count: number
}

export interface PlanResultWire {
  uid: string
  ok: boolean
  code: string | null
  message: string | null
  segment: number
  segment_count: number
  duration_ms: number
  summary: string
}

export interface MoveWire {
  ply: number
  san: string
  uci: string
  color: 'white' | 'black'
  plan: PlanWire
  result: PlanResultWire
  by: Controller
  at: number
}

export interface BoardStateWire {
  x: number
  y: number
  magnet: boolean
  homed: boolean
  state: MachineState
  uid: string | null
  label: string | null
  seg: number
  nseg: number
  speed: SpeedClass
  code: string | null
  msg: string | null
  fw: string | null
  up: number
}

export interface DeviceWire {
  connected: boolean
  transport: string | null
  connected_at: number | null
  last_error: string | null
  info: Record<string, unknown> & { fw?: string; ip?: string; homing?: boolean }
  state: BoardStateWire
  busy: boolean
  pending_prompt: string | null
}

export interface GameWire {
  fen: string
  board: (string | null)[][]
  side_to_move: 'white' | 'black'
  status: string
  in_check: boolean
  fullmove: number
  halfmove_clock: number
  controllers: { white: Controller; black: Controller }
  engine: { backend: string; level: number; depth: number; max_seconds: number }
  legal_moves: string[]
  legal_san: string[]
  history: MoveWire[]
  graveyard: { cell: string; piece: string }[]
  busy: boolean
  dry_run: boolean
  /** Manual mode: the colour you move by hand, or null when the gantry does both. */
  hand_side: 'white' | 'black' | null
  pending_prompt: string | null
  current_plan: PlanWire | null
  last_result: PlanResultWire | null
  awaiting_engine: boolean
  started_at: number
}

export interface GeometryWire {
  square_mm: number
  a1_center_mm: [number, number]
  board_center_mm: [number, number]
  cell_index_range: [number, number]
  envelope_mm: { x: [number, number]; y: [number, number] }
  piece_diameter_mm: number
  diagonal_clearance_mm: number
  graveyard_capacity: { white: number; black: number }
  unreachable_cells: string[]
}

export interface CalibrationWire {
  a1_center_x_mm: number
  a1_center_y_mm: number
  piece_diameter_mm: number
  square_mm: number
  diagonal_clearance_mm: number
  h8_center_mm: [number, number]
  unreachable_cells: string[]
  /** Compiled into the firmware: shown for reference, not editable here. */
  steps_per_mm: number
  config_path: string
  config_exists: boolean
}

export type CornerName = 'a1' | 'h1' | 'a8' | 'h8'

/** What the Pi made of four measured corner centres. */
export interface CornerFit {
  a1_center_x_mm: number
  a1_center_y_mm: number
  square_mm: number
  pitch_x_mm: number
  pitch_y_mm: number
  rotation_x_deg: number
  rotation_y_deg: number
  residuals_mm: Record<CornerName, number>
  worst_residual_mm: number
}

export interface CornersResult {
  fit: CornerFit
  warnings: string[]
  applied: boolean
  saved_to: string | null
  calibration: CalibrationWire
}

export interface MotionWire {
  steps_per_mm: number
  carry_steps_per_s: number
  travel_steps_per_s: number
  travel_multiplier: number
  carry_mm_per_s: number
  travel_mm_per_s: number
}

export interface RoutingWire {
  strategy: string
  prefer_margin_parking: boolean
  use_margin_for_routing: boolean
  max_evacuations: number
  turn_penalty_mm: number
  blocker_penalty_mm: number
}

export interface LogWire {
  id: string
  at: number
  level: LogLevel
  source: string
  message: string
}

export interface Snapshot {
  game: GameWire
  device: DeviceWire
  geometry: GeometryWire
  calibration: CalibrationWire
  motion: MotionWire
  routing: RoutingWire
  connection: { host: string; port: number; simulate: boolean; time_scale: number }
  logs: LogWire[]
}

/** Messages pushed over the WebSocket. */
export type ServerEvent =
  | ({ type: 'snapshot' } & Snapshot)
  | { type: 'state'; state: GameWire }
  | { type: 'device'; device: DeviceWire }
  | { type: 'log'; entry: LogWire }
  | { type: 'plan'; plan: PlanWire; san: string }
  | { type: 'progress'; uid: string | null; i: number; n: number; x: number; y: number; magnet?: boolean; speed?: SpeedClass }
  | { type: 'move'; move: MoveWire; state: GameWire }
  | { type: 'engine'; engine: { san: string; score: number; depth: number; nodes: number; seconds: number; source: string } }
  | { type: 'prompt'; prompt: string | null }
  | { type: 'error'; error: string; code?: string }
