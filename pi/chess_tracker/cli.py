"""Minimal text interface for playing through a game."""

from __future__ import annotations

from chess_tracker.game import Game, GameStatus, IllegalMoveError
from chess_tracker.notation import parse_san, to_fen, to_pgn
from chess_tracker.types import Color, PieceType, Square

_PIECE_GLYPHS: dict[tuple[Color, PieceType], str] = {
    (Color.WHITE, PieceType.KING): "K",
    (Color.WHITE, PieceType.QUEEN): "Q",
    (Color.WHITE, PieceType.ROOK): "R",
    (Color.WHITE, PieceType.BISHOP): "B",
    (Color.WHITE, PieceType.KNIGHT): "N",
    (Color.WHITE, PieceType.PAWN): "P",
    (Color.BLACK, PieceType.KING): "k",
    (Color.BLACK, PieceType.QUEEN): "q",
    (Color.BLACK, PieceType.ROOK): "r",
    (Color.BLACK, PieceType.BISHOP): "b",
    (Color.BLACK, PieceType.KNIGHT): "n",
    (Color.BLACK, PieceType.PAWN): "p",
}


def board_to_text(game: Game) -> str:
    lines: list[str] = []
    board = game.current.board
    for rank in range(7, -1, -1):
        row = [str(rank + 1)]
        for file in range(8):
            piece = board.get_piece(Square(file, rank))
            row.append(_PIECE_GLYPHS[(piece.color, piece.type)] if piece else ".")
        lines.append(" ".join(row))
    lines.append("  a b c d e f g h")
    return "\n".join(lines)


def main() -> None:
    game = Game()
    print("Chess Tracker — enter SAN moves, or: undo, fen, pgn, quit")
    while True:
        print()
        print(board_to_text(game))
        side = "White" if game.current.side_to_move is Color.WHITE else "Black"
        status = game.status()
        print(f"Side to move: {side}  Status: {status.name}  Result: {game.result()}")

        if status in (GameStatus.CHECKMATE, GameStatus.STALEMATE, GameStatus.DRAW):
            print("Game over.")
            break

        try:
            raw = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not raw:
            continue
        cmd = raw.lower()
        if cmd == "quit":
            break
        if cmd == "undo":
            try:
                game.undo_move()
            except ValueError as exc:
                print(exc)
            continue
        if cmd == "fen":
            print(to_fen(game.current))
            continue
        if cmd == "pgn":
            print(to_pgn(game))
            continue

        try:
            move = parse_san(raw, game.current)
            game.make_move(move)
        except (ValueError, IllegalMoveError) as exc:
            print(f"Error: {exc}")


if __name__ == "__main__":
    main()
