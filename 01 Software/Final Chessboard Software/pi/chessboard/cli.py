"""Command-line control, for when there is no browser handy.

    python -m chessboard.cli status
    python -m chessboard.cli --host 192.168.1.50 move e4
    python -m chessboard.cli plan Nf3            # show the segments, move nothing
    python -m chessboard.cli play --level 2      # play a game in the terminal
    python -m chessboard.cli square e4           # park the head over e4
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys

from chessboard.config import Config
from chessboard.geometry import BoardMap, Cell, describe
from chessboard.link import BoardLink
from chessboard.session import GameSession, MoveRejected
from chessboard.simulator import VirtualBoard
from chessboard.transport import LoopbackTransport, TcpTransport, Transport

PIECE_GLYPH = {
    "K": "♔", "Q": "♕", "R": "♖", "B": "♗",
    "N": "♘", "P": "♙", "k": "♚", "q": "♛",
    "r": "♜", "b": "♝", "n": "♞", "p": "♟",
}


def render(session: GameSession) -> str:
    lines = []
    for index, row in enumerate(session.board_rows()):
        rank = 8 - index
        cells = " ".join(PIECE_GLYPH.get(c or "", "·") for c in row)
        lines.append(f" {rank} {cells}")
    lines.append("   a b c d e f g h")
    return "\n".join(lines)


def build(args: argparse.Namespace) -> tuple[Config, GameSession, BoardLink]:
    cfg = Config.load(args.config)
    if args.host:
        cfg = dataclasses.replace(
            cfg, simulate=False,
            board=dataclasses.replace(cfg.board, host=args.host,
                                      port=args.port or cfg.board.port),
        )
    if args.simulate:
        cfg = dataclasses.replace(cfg, simulate=True)
    if args.level:
        cfg = dataclasses.replace(
            cfg, engine=dataclasses.replace(cfg.engine, level=args.level))

    board: list[VirtualBoard] = []

    def factory() -> Transport:
        if cfg.simulate:
            virtual = VirtualBoard(cfg.geometry, cfg.motion,
                                   time_scale=args.time_scale)
            board.append(virtual)
            return LoopbackTransport(virtual)
        return TcpTransport(cfg.board.host, cfg.board.port,
                            timeout=cfg.board.connect_timeout_s)

    link = BoardLink(factory, cfg.board)
    session = GameSession(cfg, link)
    return cfg, session, link


async def run(args: argparse.Namespace) -> int:
    cfg, session, link = build(args)

    if args.command == "geometry":
        print(json.dumps(describe(cfg.geometry), indent=2))
        return 0

    if args.command == "plan":
        # Planning needs no board at all.
        try:
            preview = session.preview(args.move)
        except MoveRejected as exc:
            print(f"cannot plan {args.move}: {exc.reason}", file=sys.stderr)
            return 1
        plan = preview["plan"]
        print(f"{preview['san']}  ({preview['uci']})  "
              f"~{plan['estimated_seconds']}s, "
              f"{plan['carry_mm']}mm carried, {plan['travel_mm']}mm rapid")
        for step in plan["steps"]:
            route = " -> ".join(step["route"]) or step["to"] or ""
            print(f"  [{step['kind']:8}] {step['label']}")
            if route:
                print(f"             {route}")
            for seg in step["segments"]:
                print(f"               {json.dumps(seg)}")
        for note in plan["notes"]:
            print(f"  note: {note}")
        return 0

    if not args.verbose:
        pass
    else:
        link.on_event(lambda m: print("<<", json.dumps(m)))

    target = ("the virtual board" if cfg.simulate
              else f"{cfg.board.host}:{cfg.board.port}")
    print(f"connecting to {target} ...")
    try:
        await link.start()
    except Exception as exc:
        print(f"could not connect: {exc}", file=sys.stderr)
        return 2
    print(f"connected: {link.info.get('fw', 'unknown firmware')}")

    try:
        if args.command == "status":
            print(json.dumps(link.describe(), indent=2))
            return 0

        if args.command == "home":
            result = await link.home()
            print(result.summary)
            return 0 if result.ok else 1

        if args.command == "origin":
            await link.set_origin()
            print("origin set")
            return 0

        if args.command == "square":
            x, y = BoardMap(cfg.geometry).center(Cell.from_square_name(args.square))
            print(f"{args.square} is at ({x:.1f}, {y:.1f}) mm")
            result = await link.goto(x, y)
            print(result.summary)
            return 0 if result.ok else 1

        if args.command == "move":
            try:
                record = await session.play(args.move)
            except MoveRejected as exc:
                print(f"rejected [{exc.code}]: {exc.reason}", file=sys.stderr)
                return 1
            print(f"{record.san}: {record.result['summary']}")
            print(render(session))
            return 0

        if args.command == "play":
            return await interactive(session, link)
    finally:
        await link.stop()
    return 0


async def interactive(session: GameSession, link: BoardLink) -> int:
    print("\nType a move (e4, Nf3, g1f3), or: board, undo, engine, pgn, quit\n")
    print(render(session))
    loop = asyncio.get_running_loop()
    while True:
        side = session.state_wire()["side_to_move"]
        prompt = f"\n{side} to move > "
        try:
            text = (await loop.run_in_executor(None, input, prompt)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not text:
            continue
        low = text.lower()
        if low in {"quit", "exit", "q"}:
            return 0
        if low == "board":
            print(render(session))
            continue
        if low == "pgn":
            print(session.pgn())
            continue
        if low == "undo":
            try:
                print(await session.undo())
            except MoveRejected as exc:
                print(f"  cannot undo: {exc.reason}")
            print(render(session))
            continue
        try:
            if low == "engine":
                record = await session.play_engine_move()
            else:
                record = await session.play(text)
        except MoveRejected as exc:
            print(f"  [{exc.code}] {exc.reason}")
            continue
        print(f"  {record.san} -- {record.result['summary']}")
        print(render(session))
        if session.awaiting_engine:
            try:
                record = await session.play_engine_move()
                print(f"  engine plays {record.san} -- "
                      f"{record.result['summary']}")
                print(render(session))
            except MoveRejected as exc:
                print(f"  engine: {exc.reason}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", help="board address; omit to use the simulator")
    parser.add_argument("--port", type=int)
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--time-scale", type=float, default=1.0,
                        help="speed up the simulated gantry")
    parser.add_argument("--level", type=int, choices=range(1, 6))
    parser.add_argument("--config")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="print every protocol message")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="connect and dump the board's state")
    sub.add_parser("home", help="run a homing cycle")
    sub.add_parser("origin", help="call the current position the origin")
    sub.add_parser("geometry", help="print the derived board geometry")
    sub.add_parser("play", help="play a game in the terminal")
    move = sub.add_parser("move", help="play one move on the board")
    move.add_argument("move")
    plan = sub.add_parser("plan", help="show a move's segments without moving")
    plan.add_argument("move")
    square = sub.add_parser("square", help="park the head over a square")
    square.add_argument("square")

    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
