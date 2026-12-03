"""Raspberry Pi software for the magnetic chessboard.

Layers, bottom up::

    config      physical numbers: square pitch, step rates, speeds, limits
    geometry    the extended grid and where each cell is, in millimetres
    router      centre-line path finding, and what is in the way
    planner     a chess move -> a flat list of segments for the board
    protocol    the newline-JSON wire format
    transport   TCP to the board, or loopback to the virtual one
    simulator   a virtual board that speaks the same protocol
    link        requests, replies, events, reconnects, "did it work?"
    engine      picks a move for the side you are not playing
    session     one game: validate, plan, run, commit only on success
    server      HTTP + WebSocket API for the dashboard
"""

from chessboard.config import Config

__all__ = ["Config", "__version__"]
__version__ = "1.0.0"
