import type { Square } from 'chess.js'

export type PieceColor = 'w' | 'b'
export type BoardOrientation = 'white' | 'black'

/** A move entered on the board, before the Pi has validated it. */
export interface MoveInput {
  from: Square
  to: Square
  promotion?: 'q' | 'r' | 'b' | 'n'
}
