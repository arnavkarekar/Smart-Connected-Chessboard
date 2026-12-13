"""Tests for chess_tracker.cli."""

from io import StringIO
from unittest.mock import patch

from chess_tracker.cli import board_to_text, main
from chess_tracker.game import Game


def test_board_to_text_contains_ranks() -> None:
    text = board_to_text(Game())
    assert "r n b q k b n r" in text
    assert "a b c d e f g h" in text


def test_cli_smoke() -> None:
    inputs = iter(["e4", "e5", "fen", "pgn", "undo", "quit"])
    with patch("builtins.input", side_effect=lambda *_: next(inputs)):
        with patch("sys.stdout", new_callable=StringIO) as out:
            main()
            output = out.getvalue()
    assert "Side to move" in output
    assert "rnbqkbnr/pppppppp" in output or "PPPP" in output or "/" in output
