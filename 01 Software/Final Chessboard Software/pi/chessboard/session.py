"""One game, played on one physical board.

The rule this module exists to enforce: **the game state only advances when
the board says the pieces actually moved.** A move is validated against the
rules, planned into segments, run on the board, and committed to the game only
after a ``done ok:true`` comes back. If the gantry stalls, an endstop trips or
the WiFi drops halfway through, the move is rejected and the position the Pi
believes in is the position the pieces are still in.

Because there are no piece sensors, that handshake is the only thing keeping
the Pi's idea of the board and the real board in step, so it is strict on
purpose.
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from chess_tracker.game import Game, GameStatus, IllegalMoveError
from chess_tracker.notation import parse_san, to_fen, to_pgn, to_san
from chess_tracker.rules import is_in_check, legal_moves
from chess_tracker.types import Color, Move, Piece, PieceType, Square

from chessboard.config import Config
from chessboard.engine import Engine
from chessboard.geometry import Cell, square_cell
from chessboard.link import BoardLink, PlanResult
from chessboard.planner import MovePlan, PlanError, Planner, PlanStep

Controller = Literal["human", "engine"]
Subscriber = Callable[[dict[str, Any]], Awaitable[None] | None]

PROMO_LETTERS = {
    "q": PieceType.QUEEN, "r": PieceType.ROOK,
    "b": PieceType.BISHOP, "n": PieceType.KNIGHT,
}
PIECE_CHARS = {
    (Color.WHITE, PieceType.KING): "K", (Color.WHITE, PieceType.QUEEN): "Q",
    (Color.WHITE, PieceType.ROOK): "R", (Color.WHITE, PieceType.BISHOP): "B",
    (Color.WHITE, PieceType.KNIGHT): "N", (Color.WHITE, PieceType.PAWN): "P",
    (Color.BLACK, PieceType.KING): "k", (Color.BLACK, PieceType.QUEEN): "q",
    (Color.BLACK, PieceType.ROOK): "r", (Color.BLACK, PieceType.BISHOP): "b",
    (Color.BLACK, PieceType.KNIGHT): "n", (Color.BLACK, PieceType.PAWN): "p",
}


class MoveRejected(RuntimeError):
    """The move will not be played, and the position has not changed."""

    def __init__(self, reason: str, *, code: str = "rejected",
                 detail: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code
        self.detail = detail or {}


@dataclass(slots=True)
class LogEntry:
    id: str
    at: float
    level: str
    source: str
    message: str

    def to_wire(self) -> dict[str, Any]:
        return {
            "id": self.id, "at": self.at, "level": self.level,
            "source": self.source, "message": self.message,
        }


@dataclass(slots=True)
class MoveRecord:
    ply: int
    san: str
    uci: str
    color: str
    #: None for a move made by hand in manual mode: there was no plan and the
    #: gantry was never driven, so there is nothing to report about either.
    plan: dict[str, Any] | None
    result: dict[str, Any] | None
    by: Controller
    at: float = field(default_factory=time.time)

    def to_wire(self) -> dict[str, Any]:
        return {
            "ply": self.ply, "san": self.san, "uci": self.uci,
            "color": self.color, "plan": self.plan, "result": self.result,
            "by": self.by, "at": self.at,
        }


class GameSession:
    """The thing the dashboard talks to."""

    def __init__(self, config: Config, link: BoardLink) -> None:
        self.cfg = config
        self.link = link
        self.planner = Planner(config)
        self.engine = Engine(config.engine)

        self.game = Game()
        self.controllers: dict[Color, Controller] = {
            Color.WHITE: "human",
            Color.BLACK: "engine",
        }
        #: Captured pieces, keyed by the off-board cell they are parked on.
        self.graveyard: dict[Cell, Piece] = {}
        self.history: list[MoveRecord] = []
        self.logs: list[LogEntry] = []
        self.started_at = time.time()
        self.busy = False
        self.current_plan: MovePlan | None = None
        self.last_result: PlanResult | None = None
        #: Set while a plan is waiting for the operator to do something by hand.
        self.pending_prompt: str | None = None
        self._prompt_future: asyncio.Future[bool] | None = None

        self._subscribers: list[Subscriber] = []
        self._lock = asyncio.Lock()
        self._auto_task: asyncio.Task[None] | None = None
        #: Set false to plan and report moves without driving the gantry.
        self.dry_run = False
        #: Manual mode: the colour a human moves by hand. The gantry plays the
        #: other side and never touches this one -- not to carry it, not to
        #: capture it, and not by passing underneath it.
        self.hand_side: Color | None = None

        self.link.on_event(self._on_board_event)
        self.log("info", "session", "New game. White: human, Black: engine.")

    # -------------------------------------------------------------- plumbing

    def subscribe(self, subscriber: Subscriber) -> Callable[[], None]:
        self._subscribers.append(subscriber)

        def unsubscribe() -> None:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

        return unsubscribe

    def _publish(self, kind: str, **fields: Any) -> None:
        message = {"type": kind, **fields}
        for subscriber in list(self._subscribers):
            try:
                result = subscriber(message)
                if asyncio.iscoroutine(result):
                    asyncio.get_running_loop().create_task(result)
            except RuntimeError:
                pass
            except Exception:
                pass

    def log(self, level: str, source: str, message: str) -> LogEntry:
        entry = LogEntry(uuid.uuid4().hex[:8], time.time(), level, source, message)
        self.logs.append(entry)
        del self.logs[:-400]
        self._publish("log", entry=entry.to_wire())
        return entry

    def _on_board_event(self, message: dict[str, Any]) -> None:
        name = message.get("ev")
        if name == "progress":
            self._publish("progress", **{
                k: v for k, v in message.items() if k != "ev"
            })
            self._publish("device", device=self.device_wire())
        elif name == "state":
            self._publish("device", device=self.device_wire())
        elif name in {"log", "link"}:
            self.log(str(message.get("level", "info")), "board",
                     str(message.get("msg", "")))
            self._publish("device", device=self.device_wire())
        elif name == "done":
            self._publish("device", device=self.device_wire())

    # ------------------------------------------------------------- new games

    def reset(
        self,
        *,
        white: Controller = "human",
        black: Controller = "engine",
        level: int | None = None,
        fen: str | None = None,
    ) -> None:
        self._refuse_if_waiting()
        if self.busy:
            raise MoveRejected("the board is mid-move", code="busy")
        if fen:
            from chess_tracker.notation import from_fen
            self.game = Game(from_fen(fen))
        else:
            self.game = Game()
        self.controllers = {Color.WHITE: white, Color.BLACK: black}
        if level is not None:
            from dataclasses import replace
            self.engine.cfg = replace(self.engine.cfg, level=max(1, min(5, level)))
        self.graveyard.clear()
        self.history.clear()
        self.current_plan = None
        self.last_result = None
        self.pending_prompt = None
        self.started_at = time.time()
        self.log("info", "session",
                 f"New game. White: {white}, Black: {black}, "
                 f"engine level {self.engine.cfg.level}.")
        self._publish("state", state=self.state_wire())

    # ---------------------------------------------------------------- moves

    def resolve(self, text: str) -> Move:
        """Parse a move written as SAN (``Nf3``) or as coordinates (``g1f3``)."""
        text = text.strip()
        if not text:
            raise MoveRejected("no move given", code="empty")
        legal = legal_moves(self.game.current)
        if not legal:
            raise MoveRejected("the game is over", code="finished")

        compact = text.replace("-", "").replace(" ", "")
        if len(compact) in (4, 5) and compact[0].isalpha() and compact[1].isdigit():
            try:
                src = Square.from_name(compact[:2])
                dst = Square.from_name(compact[2:4])
            except ValueError:
                src = dst = None
            if src is not None and dst is not None:
                promo = PROMO_LETTERS.get(compact[4:5].lower()) if len(compact) == 5 else None
                matches = [
                    m for m in legal
                    if m.from_square == src and m.to_square == dst
                    and (promo is None or m.promotion is promo)
                ]
                if len(matches) == 1:
                    return matches[0]
                if len(matches) > 1:
                    raise MoveRejected(
                        f"{text} is ambiguous: add the promotion piece "
                        "(e.g. e7e8q)", code="ambiguous",
                    )
                raise MoveRejected(
                    f"{src.name()}-{dst.name()} is not a legal move here",
                    code="illegal",
                    detail={"legal": [self.uci(m) for m in legal]},
                )
        try:
            return parse_san(text, self.game.current)
        except (ValueError, IllegalMoveError) as exc:
            raise MoveRejected(
                f"could not read {text!r} as a move: {exc}", code="illegal",
                detail={"legal": [to_san(m, self.game.current) for m in legal]},
            ) from exc

    @staticmethod
    def uci(move: Move) -> str:
        text = move.from_square.name() + move.to_square.name()
        if move.promotion is not None:
            text += {PieceType.QUEEN: "q", PieceType.ROOK: "r",
                     PieceType.BISHOP: "b", PieceType.KNIGHT: "n"}[move.promotion]
        return text

    def preview(self, text: str) -> dict[str, Any]:
        """Plan a move without playing it, so the UI can show the route."""
        move = self.resolve(text)
        san = to_san(move, self.game.current)
        plan = self._build_plan(move, san)
        return {"san": san, "uci": self.uci(move), "plan": plan.to_wire()}

    def _build_plan(self, move: Move, san: str) -> MovePlan:
        try:
            return self.planner.plan(
                self.game.current, move,
                head_mm=(self.link.state.x, self.link.state.y),
                graveyard_used=dict(self.graveyard),
                san=san,
                hand_side=self.hand_side,
            )
        except PlanError as exc:
            raise MoveRejected(
                f"{san} cannot be played on the board: {exc}", code="unplannable"
            ) from exc

    def _refuse_if_waiting(self) -> None:
        """Stop a new move dead while the board is waiting on a human.

        A plan that needs something done by hand holds the session lock until
        it is answered, for up to ten minutes. Without this check the next move
        does not fail -- it waits, silently, for as long as that takes, which
        looks exactly like the game having seized up. Far better to say what is
        being waited for.
        """
        if self.pending_prompt is not None:
            raise MoveRejected(
                f"the board is waiting on you: {self.pending_prompt} "
                "Confirm or cancel it, then play on.",
                code="awaiting_operator",
                detail={"prompt": self.pending_prompt},
            )

    async def play(self, text: str, *, by: Controller = "human") -> MoveRecord:
        """Validate, plan, run on the board, and only then commit."""
        self._refuse_if_waiting()
        async with self._lock:
            move = self.resolve(text)
            return await self._execute(move, by=by)

    async def move_piece(self, from_name: str, to_name: str) -> MoveRecord:
        """Sandbox: move whatever stands on one square to another.

        No legality, no turn order, no engine -- for trying the mechanism out
        rather than playing. Everything physical still applies: the route runs
        down the centre lines, anything in the way is moved aside and put back,
        and a piece already on the destination is taken to the graveyard first.
        The tracked position is updated to match, so routing stays correct for
        whatever you do next.
        """
        self._refuse_if_waiting()
        async with self._lock:
            try:
                src = Square.from_name(from_name.strip().lower())
                dst = Square.from_name(to_name.strip().lower())
            except ValueError as exc:
                raise MoveRejected(str(exc), code="bad_square") from exc
            if src == dst:
                raise MoveRejected("that is the square it is already on",
                                   code="no_move")

            board = self.game.current.board
            piece = board.get_piece(src)
            if piece is None:
                raise MoveRejected(f"there is no piece on {from_name}",
                                   code="empty_square")
            victim = board.get_piece(dst)

            move = Move(from_square=src, to_square=dst, piece=piece,
                        captured=victim)
            label = (f"{PIECE_CHARS[(piece.color, piece.type)]}"
                     f"{from_name}-{to_name}")
            return await self._execute(move, by="human", san=label,
                                       commit=self._commit_free)

    def _commit_free(self, move: Move) -> None:
        """Apply a sandbox move to the board without consulting the rules."""
        board = self.game.current.board.copy()
        board.set_piece(move.from_square, None)
        board.set_piece(move.to_square, move.piece)
        state = dataclasses.replace(self.game.current, board=board)
        # A fresh Game: the move history of a position reached by hand is not
        # a game, and offering to undo or export it as one would be a lie.
        self.game = Game(state)

    async def play_engine_move(self) -> MoveRecord:
        self._refuse_if_waiting()
        async with self._lock:
            state = self.game.current
            if not legal_moves(state):
                raise MoveRejected("the game is over", code="finished")
            picked = await asyncio.to_thread(self.engine.choose, state)
            if picked is None:
                raise MoveRejected("the engine found no move", code="finished")
            self.log("info", "engine",
                     f"{picked.san} (depth {picked.depth}, "
                     f"{picked.nodes} nodes, {picked.seconds:.2f}s, "
                     f"{picked.source})")
            self._publish("engine", engine=picked.to_wire())
            return await self._execute(picked.move, by="engine")

    async def _execute(
        self,
        move: Move,
        *,
        by: Controller,
        san: str | None = None,
        commit: Callable[[Move], None] | None = None,
    ) -> MoveRecord:
        if self.busy:
            raise MoveRejected("a move is already running", code="busy")
        san = san if san is not None else to_san(move, self.game.current)

        if self.hand_side is not None and move.piece.color is self.hand_side:
            # Manual mode: this is your piece. Nothing is planned and the
            # gantry is not driven at all -- the position moves on, and you
            # move the piece. Planning it would be worse than useless, because
            # the route would have to start by picking up a piece the machine
            # is not allowed to touch.
            return self._commit_by_hand(move, san, by=by, commit=commit)

        plan = self._build_plan(move, san)

        self.busy = True
        self.current_plan = plan
        self._publish("plan", plan=plan.to_wire(), san=san)
        self.log("info", "plan",
                 f"{san}: {len(plan.steps)} steps, {len(plan.segments)} segments, "
                 f"~{plan.estimated_seconds:.0f}s, "
                 f"{plan.carry_mm:.0f}mm carried")
        for note in plan.notes:
            self.log("info", "plan", note)

        try:
            if self.dry_run:
                result = PlanResult(uid=plan.uid, ok=True,
                                    segment_count=len(plan.segments))
                self.log("warning", "plan", "dry run: the gantry was not driven")
            elif not self.link.connected:
                raise MoveRejected(
                    "not connected to the board, so the pieces cannot be moved; "
                    "connect it or turn on dry run",
                    code="disconnected",
                )
            else:
                result = await self.link.run_plan(plan, on_prompt=self._ask_operator)
        finally:
            self.busy = False
            self.pending_prompt = None
            # Clearing here rather than on the success path alone: a failed
            # plan is finished with too, and leaving it set made the dashboard
            # show a dead plan as if the gantry were still following it.
            self.current_plan = None

        self.last_result = result
        if not result.ok:
            self.log("error", "board", f"{san} failed: {result.summary}")
            self._publish("state", state=self.state_wire())
            raise MoveRejected(
                f"the board did not complete {san}: {result.summary}. "
                "The position has not been changed.",
                code=result.code or "board_failed",
                detail=result.to_wire(),
            )

        # The pieces moved, so now the game may advance.
        self._commit_graveyard(plan)
        if commit is not None:
            commit(move)
        else:
            self.game.make_move(move)
        record = MoveRecord(
            ply=len(self.game.move_history),
            san=san, uci=self.uci(move),
            color="white" if move.piece.color is Color.WHITE else "black",
            plan=plan.to_wire(), result=result.to_wire(), by=by,
        )
        self.history.append(record)
        self.log("success", "board", f"{san} done ({result.summary})")
        self._publish("move", move=record.to_wire(), state=self.state_wire())
        self._announce_status()
        await self.park_head()
        return record

    def _commit_by_hand(
        self,
        move: Move,
        san: str,
        *,
        by: Controller,
        commit: Callable[[Move], None] | None = None,
    ) -> MoveRecord:
        """Record a move the human makes with their own hand."""
        src = square_cell(move.from_square).label()
        dst = square_cell(move.to_square).label()
        self.log("warning", "operator",
                 f"{san}: move it by hand, {src} to {dst}"
                 + (f", and take the piece on {dst} off the board"
                    if move.captured is not None else ""))
        if commit is not None:
            commit(move)
        else:
            self.game.make_move(move)
        record = MoveRecord(
            ply=len(self.game.move_history),
            san=san, uci=self.uci(move),
            color="white" if move.piece.color is Color.WHITE else "black",
            plan=None, result=None, by=by,
        )
        self.history.append(record)
        self.log("success", "board", f"{san} recorded; you moved it")
        self._publish("move", move=record.to_wire(), state=self.state_wire())
        self._announce_status()
        return record

    async def park_head(self) -> Cell | None:
        """Leave the head on an empty cell between moves.

        Deliberately *after* the move is committed, and deliberately unable to
        fail it. The pieces have already been moved by the time this runs, so
        a park that cannot complete -- the board busy, the link dropped -- must
        not turn a move that physically happened into a rejected one. It is
        tidying, not part of the move.
        """
        if self.dry_run or not self.link.connected:
            return None
        occ = self.planner.occupancy(self.game.current)
        occ.update(self.graveyard)
        head = None
        state = self.link.state
        if state is not None:
            head = (state.x, state.y)
        cell = self.planner.bmap.rest_cell(occ, near=head)
        if cell is None:
            self.log("warning", "board", "nowhere free to park the head")
            return None
        x, y = self.planner.bmap.center(cell)
        try:
            result = await self.link.goto(x, y, "travel")
        except Exception as exc:
            self.log("warning", "board", f"could not park the head: {exc}")
            return None
        if not result.ok:
            self.log("warning", "board",
                     f"could not park the head: {result.summary}")
            return None
        self.log("info", "board", f"head parked on {cell.label()}")
        return cell

    def _commit_graveyard(self, plan: MovePlan) -> None:
        """Mirror the plan's off-board traffic into the graveyard map."""
        for step in plan.steps:
            if step.kind == "capture" and step.to_cell is not None:
                src, dst = step.from_cell, step.to_cell
                if src is None or dst is None or dst.is_square:
                    continue
                piece = self.game.current.board.get_piece(
                    Square(src.file, src.rank)
                ) if src.is_square else self.graveyard.get(src)
                if piece is not None:
                    self.graveyard[dst] = piece
            elif step.kind == "spawn" and step.from_cell is not None:
                self.graveyard.pop(step.from_cell, None)

    async def _ask_operator(self, prompt: str) -> bool:
        """Pause the plan and wait for the dashboard to confirm."""
        loop = asyncio.get_running_loop()
        self.pending_prompt = prompt
        self._prompt_future = loop.create_future()
        self.log("warning", "operator", prompt)
        self._publish("prompt", prompt=prompt)
        try:
            return await asyncio.wait_for(self._prompt_future, 600.0)
        except asyncio.TimeoutError:
            self.log("error", "operator", "nobody confirmed within 10 minutes")
            return False
        finally:
            self.pending_prompt = None
            self._prompt_future = None
            self._publish("prompt", prompt=None)

    def confirm_prompt(self, confirmed: bool = True) -> None:
        future = self._prompt_future
        if future is None or future.done():
            if self.pending_prompt is not None:
                # A prompt with no live waiter cannot be answered, and leaving
                # it set would lock out every move, undo and new game. Clear it
                # so the session is usable again.
                self.pending_prompt = None
                self._publish("prompt", prompt=None)
                self.log("warning", "operator",
                         "cleared a prompt that nothing was waiting on")
                return
            raise MoveRejected("nothing is waiting to be confirmed", code="no_prompt")
        future.set_result(confirmed)

    # ----------------------------------------------------------------- undo

    async def undo(self) -> dict[str, Any]:
        """Take back the last move, driving the pieces back if it is safe to.

        Castling, promotion and en passant are refused: putting those back is
        several transfers whose intermediate positions are not legal chess, and
        quietly getting it wrong is worse than saying no.
        """
        self._refuse_if_waiting()
        async with self._lock:
            if self.busy:
                raise MoveRejected("the board is mid-move", code="busy")
            if not self.game.move_history:
                raise MoveRejected("no move to take back", code="empty")
            move = self.game.move_history[-1]
            san = self.history[-1].san if self.history else "the last move"
            if move.is_castle or move.promotion is not None or move.is_en_passant:
                raise MoveRejected(
                    f"{san} cannot be undone on the board automatically. "
                    "Reset the pieces by hand, then use 'resync'.",
                    code="unsupported",
                )

            plan = self._build_undo_plan(move, san)
            if plan is not None and not self.dry_run:
                if not self.link.connected:
                    raise MoveRejected("not connected to the board",
                                       code="disconnected")
                self.busy = True
                self._publish("plan", plan=plan.to_wire(), san=f"undo {san}")
                try:
                    result = await self.link.run_plan(plan)
                finally:
                    self.busy = False
                if not result.ok:
                    raise MoveRejected(
                        f"could not put the pieces back: {result.summary}",
                        code=result.code or "board_failed",
                    )

            if plan is not None:
                # Also in dry run: the position is about to go back to before
                # the capture, so the captured piece stands on the board again.
                # Leaving it in the graveyard too would have it exist twice,
                # and the planner would route around a ring cell that is free.
                for step in plan.steps:
                    if step.kind == "spawn" and step.from_cell is not None:
                        self.graveyard.pop(step.from_cell, None)

            self.game.undo_move()
            if self.history:
                self.history.pop()
            self.log("info", "session", f"took back {san}")
            self._publish("state", state=self.state_wire())
            return {"undone": san, "fen": to_fen(self.game.current)}

    def _build_undo_plan(self, move: Move, san: str) -> MovePlan | None:
        """Reverse transfer, plus the captured piece coming back if there was one."""
        from chessboard.planner import _Context

        src = square_cell(move.from_square)
        dst = square_cell(move.to_square)
        piece = move.piece
        occ = self.planner.occupancy(self.game.current)
        occ.update(self.graveyard)
        ctx = _Context(planner=self.planner, occ=occ,
                       head=(self.link.state.x, self.link.state.y))
        plan = MovePlan(uid=uuid.uuid4().hex[:12], san=f"undo {san}",
                        label=f"undo {dst.label()}-{src.label()}")
        try:
            ctx.transfer(plan, dst, src, piece,
                         label=f"put the piece back on {src.label()}")
            if move.captured is not None:
                slot = ctx.find_graveyard_piece(move.captured.color,
                                                move.captured.type)
                if slot is None:
                    plan.steps.append(PlanStep(
                        kind="manual",
                        label=f"replace the captured piece on {dst.label()}",
                        prompt=f"Put the captured piece back on {dst.label()}, "
                               "then confirm.",
                        to_cell=dst,
                    ))
                else:
                    ctx.transfer(plan, slot, dst, move.captured, kind="spawn",
                                 label=f"bring the captured piece back to "
                                       f"{dst.label()}")
        except PlanError as exc:
            raise MoveRejected(
                f"cannot put the pieces back for {san}: {exc}", code="unplannable"
            ) from exc
        ctx.finish(plan)
        return plan

    def resync(self, fen: str | None = None) -> dict[str, Any]:
        """Declare what the pieces actually look like, after a manual fix."""
        from chess_tracker.notation import from_fen
        self._refuse_if_waiting()
        if self.busy:
            raise MoveRejected("the board is mid-move", code="busy")
        if fen:
            self.game = Game(from_fen(fen))
            self.history.clear()
            # A FEN is the whole truth about where the pieces are. Keeping the
            # old graveyard would leave the planner believing in ring cells
            # occupied by pieces the declared position says do not exist, so it
            # would refuse to park captures there.
            self.graveyard.clear()
            self.current_plan = None
            self.log("warning", "session", f"position replaced by hand: {fen}")
        else:
            self.log("info", "session", "position confirmed as-is")
        self._publish("state", state=self.state_wire())
        return {"fen": to_fen(self.game.current)}

    # -------------------------------------------------------------- autoplay

    def _announce_status(self) -> None:
        status = self.game.status()
        if status is GameStatus.CHECKMATE:
            winner = "Black" if self.game.current.side_to_move is Color.WHITE else "White"
            self.log("success", "session", f"Checkmate. {winner} wins.")
        elif status is GameStatus.STALEMATE:
            self.log("info", "session", "Stalemate. Draw.")
        elif status is GameStatus.DRAW:
            self.log("info", "session", "Draw.")
        elif status is GameStatus.CHECK:
            self.log("warning", "session", "Check.")

    @property
    def side_to_move(self) -> Color:
        return self.game.current.side_to_move

    @property
    def awaiting_engine(self) -> bool:
        return (
            self.controllers[self.side_to_move] == "engine"
            and self.game.status() not in {
                GameStatus.CHECKMATE, GameStatus.STALEMATE, GameStatus.DRAW,
            }
            and bool(legal_moves(self.game.current))
        )

    def start_autoplay(self) -> None:
        """Have the engine take its turn as soon as it is its turn."""
        if self._auto_task is not None and not self._auto_task.done():
            return
        self._auto_task = asyncio.create_task(self._autoplay())

    async def _autoplay(self) -> None:
        try:
            while self.awaiting_engine:
                await asyncio.sleep(0.2)
                if self.busy:
                    continue
                try:
                    await self.play_engine_move()
                except MoveRejected as exc:
                    self.log("error", "engine", exc.reason)
                    self._publish("error", error=exc.reason, code=exc.code)
                    return
        except asyncio.CancelledError:
            raise
        finally:
            self._auto_task = None

    # ------------------------------------------------------------ snapshots

    def board_rows(self) -> list[list[str | None]]:
        rows: list[list[str | None]] = []
        for rank in range(7, -1, -1):
            row: list[str | None] = []
            for file in range(8):
                piece = self.game.current.board.get_piece(Square(file, rank))
                row.append(PIECE_CHARS[(piece.color, piece.type)] if piece else None)
            rows.append(row)
        return rows

    def device_wire(self) -> dict[str, Any]:
        info = self.link.describe()
        info["busy"] = self.busy
        info["pending_prompt"] = self.pending_prompt
        return info

    def state_wire(self) -> dict[str, Any]:
        state = self.game.current
        status = self.game.status()
        legal = legal_moves(state)
        return {
            "fen": to_fen(state),
            "board": self.board_rows(),
            "side_to_move": "white" if state.side_to_move is Color.WHITE else "black",
            "status": status.name.lower(),
            "in_check": is_in_check(state, state.side_to_move),
            "result": self.game.result() if hasattr(self.game, "result") else None,
            "fullmove": state.fullmove_number,
            "halfmove_clock": state.halfmove_clock,
            "controllers": {
                "white": self.controllers[Color.WHITE],
                "black": self.controllers[Color.BLACK],
            },
            "engine": self.engine.describe(),
            "legal_moves": sorted(self.uci(m) for m in legal),
            "legal_san": sorted(to_san(m, state) for m in legal),
            "history": [r.to_wire() for r in self.history],
            "graveyard": [
                {"cell": cell.label(),
                 "piece": PIECE_CHARS[(p.color, p.type)]}
                for cell, p in sorted(self.graveyard.items())
            ],
            "busy": self.busy,
            "dry_run": self.dry_run,
            "hand_side": (
                None if self.hand_side is None
                else ("white" if self.hand_side is Color.WHITE else "black")
            ),
            "pending_prompt": self.pending_prompt,
            "current_plan": self.current_plan.to_wire() if self.current_plan else None,
            "last_result": self.last_result.to_wire() if self.last_result else None,
            "awaiting_engine": self.awaiting_engine,
            "started_at": self.started_at,
        }

    def pgn(self) -> str:
        return to_pgn(self.game, {
            "Event": "Smart Chessboard",
            "White": self.controllers[Color.WHITE].title(),
            "Black": self.controllers[Color.BLACK].title(),
        })
