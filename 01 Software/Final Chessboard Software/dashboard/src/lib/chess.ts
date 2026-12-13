/**
 * Chess helpers for the browser.
 *
 * The Pi is the authority on the position and on what is legal; chess.js runs
 * here only so the board can highlight legal moves and accept drag and drop
 * without a round trip for every hover.
 */
import { Chess, DEFAULT_POSITION, SQUARES, type Move, type PieceSymbol, type Square } from 'chess.js'
import type { PieceColor } from '@/types/game'

export { Chess, DEFAULT_POSITION, SQUARES }
export type { Move, Square, PieceSymbol }

export const COLOR_NAME: Record<PieceColor, string> = { w: 'White', b: 'Black' }

export const PIECE_VALUES: Record<PieceSymbol, number> = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 0 }

export function opposite(color: PieceColor): PieceColor {
  return color === 'w' ? 'b' : 'w'
}

export function isPromotionMove(chess: Chess, from: Square, to: Square) {
  const piece = chess.get(from)
  if (!piece || piece.type !== 'p') return false
  const rank = to[1]
  return (piece.color === 'w' && rank === '8') || (piece.color === 'b' && rank === '1')
}

export function findKingInCheck(chess: Chess): Square | null {
  if (!chess.inCheck()) return null
  const turn = chess.turn()
  for (const square of SQUARES) {
    const piece = chess.get(square)
    if (piece && piece.type === 'k' && piece.color === turn) return square
  }
  return null
}

/**
 * A Chess for a position that may not be legal.
 *
 * The sandbox can reach positions the rules cannot -- a king taken off the
 * board is the obvious one -- and chess.js refuses to load those at all. The
 * board still has to draw, so fall back to a game that parses. Only the
 * legality helpers lose their meaning, and in the sandbox nothing asks them.
 */
export function chessFromFen(fen: string): Chess {
  try {
    return new Chess(fen)
  } catch {
    try {
      // Skip validation: the pieces are what matters for drawing.
      const chess = new Chess()
      chess.load(fen, { skipValidation: true })
      return chess
    } catch {
      return new Chess()
    }
  }
}

/** Replay a list of SAN moves so the move list and board history work locally. */
export function replay(sans: string[], startFen = DEFAULT_POSITION): { chess: Chess; history: Move[] } {
  const chess = new Chess(startFen)
  for (const san of sans) {
    try {
      chess.move(san)
    } catch {
      break
    }
  }
  return { chess, history: chess.history({ verbose: true }) }
}

/** Which pieces each side has lost, and the resulting material lead. */
export function capturedFromFen(fen: string) {
  const start: Record<string, number> = { p: 8, n: 2, b: 2, r: 2, q: 1, k: 1 }
  const present: Record<PieceColor, Record<string, number>> = {
    w: { p: 0, n: 0, b: 0, r: 0, q: 0, k: 0 },
    b: { p: 0, n: 0, b: 0, r: 0, q: 0, k: 0 },
  }
  for (const char of fen.split(' ')[0] ?? '') {
    if (!/[a-zA-Z]/.test(char)) continue
    const color: PieceColor = char === char.toUpperCase() ? 'w' : 'b'
    present[color][char.toLowerCase()] += 1
  }
  const lost = (color: PieceColor): PieceSymbol[] => {
    const out: PieceSymbol[] = []
    for (const type of ['q', 'r', 'b', 'n', 'p'] as PieceSymbol[]) {
      const missing = Math.max(0, start[type] - present[color][type])
      for (let i = 0; i < missing; i++) out.push(type)
    }
    return out
  }
  const value = (color: PieceColor) =>
    (['q', 'r', 'b', 'n', 'p'] as PieceSymbol[]).reduce(
      (sum, type) => sum + present[color][type] * PIECE_VALUES[type],
      0,
    )
  return {
    lostByWhite: lost('w'),
    lostByBlack: lost('b'),
    materialDiff: value('w') - value('b'),
  }
}

export function fileSafe(name: string) {
  return name.replace(/[^a-z0-9-_]+/gi, '-').replace(/-+/g, '-').replace(/^-|-$/g, '').toLowerCase()
}
