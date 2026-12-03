"""The opponent. Picks a move for whichever side the human is not playing.

Alpha-beta over the project's own ``chess_tracker`` rules, with iterative
deepening under a wall-clock budget so a move always arrives in bounded time
however slow the Pi is. Levels 1-5 trade strength for speed; level 1 plays
loosely on purpose so a game is winnable.

This is not a strong engine and does not try to be -- the interesting part of
the project is downstream of it. If ``stockfish`` happens to be on the Pi's
PATH it is used instead, which costs nothing and plays far better.
"""

from __future__ import annotations

import math
import random
import shutil
import subprocess
import time
from dataclasses import dataclass

from chess_tracker.notation import to_fen, to_san
from chess_tracker.rules import is_in_check, legal_moves
from chess_tracker.state import GameState
from chess_tracker.types import Color, Move, PieceType, Square

from chessboard.config import EngineConfig

VALUES = {
    PieceType.PAWN: 100,
    PieceType.KNIGHT: 320,
    PieceType.BISHOP: 330,
    PieceType.ROOK: 500,
    PieceType.QUEEN: 900,
    PieceType.KING: 0,
}

MATE = 1_000_000

# Centre-seeking bonuses, in centipawns, indexed [rank][file] from white's view.
_CENTRE = (
    (0, 2, 4, 6, 6, 4, 2, 0),
    (2, 6, 10, 12, 12, 10, 6, 2),
    (4, 10, 16, 20, 20, 16, 10, 4),
    (6, 12, 20, 26, 26, 20, 12, 6),
    (6, 12, 20, 26, 26, 20, 12, 6),
    (4, 10, 16, 20, 20, 16, 10, 4),
    (2, 6, 10, 12, 12, 10, 6, 2),
    (0, 2, 4, 6, 6, 4, 2, 0),
)

#: Encourage pawns forward and keep the king off the centre in the opening.
_PAWN_PUSH = (0, 0, 4, 10, 20, 36, 60, 0)

DEPTH_FOR_LEVEL = {1: 1, 2: 2, 3: 3, 4: 3, 5: 4}
NOISE_FOR_LEVEL = {1: 120, 2: 45, 3: 12, 4: 4, 5: 0}


@dataclass(slots=True)
class EngineMove:
    move: Move
    san: str
    score: int
    depth: int
    nodes: int
    seconds: float
    source: str

    def to_wire(self) -> dict[str, object]:
        return {
            "san": self.san,
            "from": self.move.from_square.name(),
            "to": self.move.to_square.name(),
            "score": self.score,
            "depth": self.depth,
            "nodes": self.nodes,
            "seconds": round(self.seconds, 3),
            "source": self.source,
        }


def evaluate(state: GameState) -> int:
    """Static score in centipawns, positive meaning white is better."""
    score = 0
    for rank in range(8):
        for file in range(8):
            piece = state.board.get_piece(Square(file, rank))
            if piece is None:
                continue
            value = VALUES[piece.type] + _CENTRE[rank][file]
            if piece.type is PieceType.PAWN:
                row = rank if piece.color is Color.WHITE else 7 - rank
                value += _PAWN_PUSH[row]
            score += value if piece.color is Color.WHITE else -value
    return score


def _order(state: GameState, moves: list[Move]) -> list[Move]:
    """Captures first, biggest first: cheap but it prunes a lot."""
    def key(move: Move) -> tuple[int, int]:
        if move.captured is None:
            return (1, 0)
        gain = VALUES[move.captured.type] - VALUES[move.piece.type]
        return (0, -gain)
    return sorted(moves, key=key)


class SearchTimeout(Exception):
    pass


class Engine:
    """Chooses a move for one side."""

    def __init__(self, config: EngineConfig | None = None) -> None:
        self.cfg = config or EngineConfig()
        self.nodes = 0
        self._deadline = math.inf
        self._stockfish = shutil.which("stockfish")

    @property
    def backend(self) -> str:
        return "stockfish" if self._stockfish else "builtin"

    def describe(self) -> dict[str, object]:
        return {
            "backend": self.backend,
            "level": self.cfg.level,
            "depth": DEPTH_FOR_LEVEL.get(self.cfg.level, 3),
            "max_seconds": self.cfg.max_seconds,
        }

    # ------------------------------------------------------------- choosing

    def choose(self, state: GameState, level: int | None = None) -> EngineMove | None:
        moves = legal_moves(state)
        if not moves:
            return None
        lvl = max(1, min(5, level if level is not None else self.cfg.level))
        started = time.monotonic()

        if self._stockfish:
            picked = self._ask_stockfish(state, moves, lvl)
            if picked is not None:
                return EngineMove(
                    move=picked, san=to_san(picked, state), score=0,
                    depth=DEPTH_FOR_LEVEL[lvl], nodes=0,
                    seconds=time.monotonic() - started, source="stockfish",
                )

        self.nodes = 0
        self._deadline = started + max(self.cfg.max_seconds, 0.05)
        white = state.side_to_move is Color.WHITE
        target_depth = DEPTH_FOR_LEVEL[lvl]
        noise = NOISE_FOR_LEVEL[lvl]

        best = moves[0]
        best_score = -MATE if white else MATE
        reached = 0

        for depth in range(1, target_depth + 1):
            try:
                scored: list[tuple[int, Move]] = []
                for move in _order(state, moves):
                    value = self._search(
                        state.apply(move), depth - 1, -MATE * 2, MATE * 2,
                        not white,
                    )
                    if noise:
                        value += random.randint(-noise, noise)
                    scored.append((value, move))
            except SearchTimeout:
                break
            reached = depth
            scored.sort(key=lambda item: item[0], reverse=white)
            best_score, best = scored[0]
            # Search the previous iteration's best first next time around.
            moves = [m for _, m in scored]

        return EngineMove(
            move=best, san=to_san(best, state), score=best_score,
            depth=reached or 1, nodes=self.nodes,
            seconds=time.monotonic() - started, source="builtin",
        )

    def _search(self, state: GameState, depth: int, alpha: int, beta: int,
                maximising: bool) -> int:
        self.nodes += 1
        if self.nodes % 256 == 0 and time.monotonic() > self._deadline:
            raise SearchTimeout

        moves = legal_moves(state)
        if not moves:
            if is_in_check(state, state.side_to_move):
                # Prefer the shortest mate, and the longest escape.
                return -MATE - depth if maximising else MATE + depth
            return 0
        if depth <= 0:
            return evaluate(state)

        if maximising:
            value = -MATE * 2
            for move in _order(state, moves):
                value = max(value, self._search(
                    state.apply(move), depth - 1, alpha, beta, False))
                alpha = max(alpha, value)
                if alpha >= beta:
                    break
            return value
        value = MATE * 2
        for move in _order(state, moves):
            value = min(value, self._search(
                state.apply(move), depth - 1, alpha, beta, True))
            beta = min(beta, value)
            if alpha >= beta:
                break
        return value

    # ------------------------------------------------------------ stockfish

    def _ask_stockfish(self, state: GameState, moves: list[Move],
                       level: int) -> Move | None:
        """Use a local stockfish if one is installed. Best effort only."""
        skill = {1: 0, 2: 3, 3: 8, 4: 13, 5: 20}[level]
        movetime = int(min(self.cfg.max_seconds, 2.0) * 1000)
        script = (
            f"uci\nsetoption name Skill Level value {skill}\n"
            f"position fen {to_fen(state)}\n"
            f"go movetime {movetime}\nquit\n"
        )
        try:
            out = subprocess.run(
                [self._stockfish], input=script, capture_output=True,
                text=True, timeout=self.cfg.max_seconds + 3.0,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            self._stockfish = None
            return None

        best_uci = ""
        for line in out.splitlines():
            if line.startswith("bestmove"):
                parts = line.split()
                if len(parts) > 1:
                    best_uci = parts[1]
                break
        if not best_uci or best_uci == "(none)":
            return None
        for move in moves:
            uci = move.from_square.name() + move.to_square.name()
            if move.promotion is not None:
                uci += {
                    PieceType.QUEEN: "q", PieceType.ROOK: "r",
                    PieceType.BISHOP: "b", PieceType.KNIGHT: "n",
                }[move.promotion]
            if uci == best_uci:
                return move
        return None
