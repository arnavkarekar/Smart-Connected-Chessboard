"""SAN, FEN, and PGN notation."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from chess_tracker.board import Board
from chess_tracker.rules import is_checkmate, is_in_check, legal_moves
from chess_tracker.state import CastlingRights, GameState
from chess_tracker.types import Color, Move, Piece, PieceType, Square

if TYPE_CHECKING:
    from chess_tracker.game import Game

_PIECE_TO_CHAR: dict[PieceType, str] = {
    PieceType.KING: "K",
    PieceType.QUEEN: "Q",
    PieceType.ROOK: "R",
    PieceType.BISHOP: "B",
    PieceType.KNIGHT: "N",
    PieceType.PAWN: "P",
}

_CHAR_TO_PIECE: dict[str, PieceType] = {
    "K": PieceType.KING,
    "Q": PieceType.QUEEN,
    "R": PieceType.ROOK,
    "B": PieceType.BISHOP,
    "N": PieceType.KNIGHT,
    "P": PieceType.PAWN,
}

_FEN_CHAR: dict[tuple[Color, PieceType], str] = {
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

_FEN_TO_PIECE: dict[str, Piece] = {
    ch: Piece(color, ptype) for (color, ptype), ch in _FEN_CHAR.items()
}


def position_key(state: GameState) -> str:
    """Placement + side + castling + EP for threefold repetition."""
    parts = to_fen(state).split()
    return " ".join(parts[:4])


def to_fen(state: GameState) -> str:
    ranks: list[str] = []
    for rank in range(7, -1, -1):
        empty = 0
        chars: list[str] = []
        for file in range(8):
            piece = state.board.get_piece(Square(file, rank))
            if piece is None:
                empty += 1
            else:
                if empty:
                    chars.append(str(empty))
                    empty = 0
                chars.append(_FEN_CHAR[(piece.color, piece.type)])
        if empty:
            chars.append(str(empty))
        ranks.append("".join(chars))
    placement = "/".join(ranks)

    side = "w" if state.side_to_move is Color.WHITE else "b"

    cr = state.castling_rights
    castling = ""
    if cr.K:
        castling += "K"
    if cr.Q:
        castling += "Q"
    if cr.k:
        castling += "k"
    if cr.q:
        castling += "q"
    if not castling:
        castling = "-"

    ep = state.en_passant_target.name() if state.en_passant_target else "-"

    return (
        f"{placement} {side} {castling} {ep} "
        f"{state.halfmove_clock} {state.fullmove_number}"
    )


def from_fen(text: str) -> GameState:
    parts = text.strip().split()
    if len(parts) != 6:
        raise ValueError(f"Invalid FEN: expected 6 fields, got {len(parts)}")

    placement, side, castling, ep, halfmove, fullmove = parts
    board = Board()
    ranks = placement.split("/")
    if len(ranks) != 8:
        raise ValueError(f"Invalid FEN placement: {placement}")

    for rank_idx, rank_str in enumerate(ranks):
        rank = 7 - rank_idx
        file = 0
        for ch in rank_str:
            if ch.isdigit():
                file += int(ch)
            else:
                if ch not in _FEN_TO_PIECE:
                    raise ValueError(f"Invalid FEN piece: {ch}")
                if file > 7:
                    raise ValueError("Invalid FEN: too many squares in rank")
                board.set_piece(Square(file, rank), _FEN_TO_PIECE[ch])
                file += 1
        if file != 8:
            raise ValueError(f"Invalid FEN rank length: {rank_str}")

    side_to_move = Color.WHITE if side == "w" else Color.BLACK
    rights = CastlingRights(
        white_kingside="K" in castling,
        white_queenside="Q" in castling,
        black_kingside="k" in castling,
        black_queenside="q" in castling,
    )
    en_passant = None if ep == "-" else Square.from_name(ep)

    return GameState(
        board=board,
        side_to_move=side_to_move,
        castling_rights=rights,
        en_passant_target=en_passant,
        halfmove_clock=int(halfmove),
        fullmove_number=int(fullmove),
    )


def to_san(move: Move, state: GameState) -> str:
    """Convert move to SAN given the state *before* the move."""
    if move.is_castle:
        san = "O-O-O" if move.to_square.file < move.from_square.file else "O-O"
    else:
        piece_letter = ""
        if move.piece.type is not PieceType.PAWN:
            piece_letter = _PIECE_TO_CHAR[move.piece.type]

        disambiguator = _disambiguator(move, state)
        capture = ""
        if move.captured is not None or move.is_en_passant:
            capture = "x"
            if move.piece.type is PieceType.PAWN:
                capture = move.from_square.name()[0] + "x"

        dest = move.to_square.name()
        promo = f"={_PIECE_TO_CHAR[move.promotion]}" if move.promotion else ""

        if move.piece.type is PieceType.PAWN and move.captured is None and not move.is_en_passant:
            san = f"{dest}{promo}"
        elif move.piece.type is PieceType.PAWN:
            san = f"{capture}{dest}{promo}"
        else:
            san = f"{piece_letter}{disambiguator}{capture}{dest}{promo}"

    new_state = state.apply(move)
    if is_checkmate(new_state):
        san += "#"
    elif is_in_check(new_state, new_state.side_to_move):
        san += "+"
    return san


def _disambiguator(move: Move, state: GameState) -> str:
    if move.piece.type is PieceType.PAWN or move.is_castle:
        return ""

    others: list[Move] = []
    for m in legal_moves(state):
        if (
            m.piece.type is move.piece.type
            and m.to_square == move.to_square
            and m.from_square != move.from_square
            and m.promotion == move.promotion
        ):
            others.append(m)

    if not others:
        return ""

    same_file = any(m.from_square.file == move.from_square.file for m in others)
    same_rank = any(m.from_square.rank == move.from_square.rank for m in others)

    if not same_file:
        return move.from_square.name()[0]
    if not same_rank:
        return move.from_square.name()[1]
    return move.from_square.name()


def parse_san(text: str, state: GameState) -> Move:
    """Parse a SAN move in the context of state."""
    raw = text.strip()
    if not raw:
        raise ValueError("Empty SAN")

    cleaned = raw.rstrip("+#")
    legal = legal_moves(state)

    if cleaned in ("O-O", "0-0"):
        for m in legal:
            if m.is_castle and m.to_square.file > m.from_square.file:
                return m
        raise ValueError(f"Illegal castling: {text}")
    if cleaned in ("O-O-O", "0-0-0"):
        for m in legal:
            if m.is_castle and m.to_square.file < m.from_square.file:
                return m
        raise ValueError(f"Illegal castling: {text}")

    match = re.match(
        r"^(?:(?P<piece>[KQRBN])(?P<spec>[a-h]?[1-8]?)|(?P<pawn_file>[a-h]))?"
        r"(?P<capture>x)?"
        r"(?P<to>[a-h][1-8])"
        r"(?:=(?P<promo>[QRBN]))?$",
        cleaned,
    )
    if not match:
        raise ValueError(f"Cannot parse SAN: {text}")

    to_sq = Square.from_name(match.group("to"))
    promo = (
        _CHAR_TO_PIECE[match.group("promo")] if match.group("promo") else None
    )

    from_file: int | None = None
    from_rank: int | None = None
    piece_type: PieceType

    if match.group("piece"):
        piece_type = _CHAR_TO_PIECE[match.group("piece")]
        spec = match.group("spec") or ""
        for ch in spec:
            if "a" <= ch <= "h":
                from_file = ord(ch) - ord("a")
            elif "1" <= ch <= "8":
                from_rank = int(ch) - 1
    else:
        piece_type = PieceType.PAWN
        if match.group("pawn_file"):
            from_file = ord(match.group("pawn_file")) - ord("a")

    candidates = [
        m
        for m in legal
        if m.to_square == to_sq
        and m.piece.type is piece_type
        and (from_file is None or m.from_square.file == from_file)
        and (from_rank is None or m.from_square.rank == from_rank)
        and (promo is None or m.promotion is promo)
    ]

    if promo is None and any(m.promotion for m in candidates):
        # SAN omitted promotion — only accept if a single unique promotion type
        # is not required; require =X when multiple promotion choices exist.
        candidates = [m for m in candidates if m.promotion is None] or candidates
        promo_types = {m.promotion for m in candidates}
        if len(promo_types) > 1:
            raise ValueError(f"Ambiguous move: {text}")

    # Collapse identical from/to with different promotions only when promo set
    unique_from = {(m.from_square, m.promotion) for m in candidates}
    if len(candidates) == 0:
        raise ValueError(f"Illegal move: {text}")
    if len(unique_from) > 1:
        raise ValueError(f"Ambiguous move: {text}")
    return candidates[0]


def to_pgn(game: Game, headers: dict[str, str] | None = None) -> str:
    default_headers = {
        "Event": "?",
        "Site": "?",
        "Date": "????.??.??",
        "Round": "?",
        "White": "?",
        "Black": "?",
        "Result": game.result(),
    }
    if headers:
        default_headers.update(headers)

    lines = [f'[{k} "{v}"]' for k, v in default_headers.items()]
    lines.append("")

    san_moves: list[str] = []
    if game.move_history:
        start = game.past_states[0]
        temp_state = start
        for move in game.move_history:
            san_moves.append(to_san(move, temp_state))
            temp_state = temp_state.apply(move)

        fullmove = start.fullmove_number
        side = start.side_to_move
        movetext_parts: list[str] = []
        i = 0
        while i < len(san_moves):
            if side is Color.WHITE:
                movetext_parts.append(f"{fullmove}.")
                movetext_parts.append(san_moves[i])
                i += 1
                side = Color.BLACK
            else:
                movetext_parts.append(f"{fullmove}...")
                movetext_parts.append(san_moves[i])
                i += 1
                side = Color.WHITE
                fullmove += 1
                continue
            if i < len(san_moves):
                movetext_parts.append(san_moves[i])
                i += 1
                side = Color.WHITE
                fullmove += 1
        movetext_parts.append(game.result())
        lines.append(" ".join(movetext_parts))
    else:
        lines.append(game.result())

    return "\n".join(lines) + "\n"


def from_pgn(text: str) -> Game:
    from chess_tracker.game import Game

    headers: dict[str, str] = {}
    body_lines: list[str] = []
    for line in text.splitlines():
        line_stripped = line.strip()
        if line_stripped.startswith("[") and line_stripped.endswith("]"):
            m = re.match(r'\[(\w+)\s+"(.*)"\]', line_stripped)
            if m:
                headers[m.group(1)] = m.group(2)
        elif line_stripped:
            body_lines.append(line_stripped)

    movetext = " ".join(body_lines)
    # Remove comments {...} and ;...
    movetext = re.sub(r"\{[^}]*\}", " ", movetext)
    movetext = re.sub(r";[^\n]*", " ", movetext)
    # Remove NAGs $N
    movetext = re.sub(r"\$\d+", " ", movetext)
    # Remove result tokens at end
    movetext = re.sub(r"\s+(1-0|0-1|1/2-1/2|\*)\s*$", "", movetext)
    # Remove move numbers
    movetext = re.sub(r"\d+\.+", " ", movetext)
    tokens = movetext.split()

    fen = headers.get("FEN")
    if fen:
        game = Game(from_fen(fen))
    else:
        game = Game()

    for token in tokens:
        if token in ("1-0", "0-1", "1/2-1/2", "*"):
            continue
        move = parse_san(token, game.current)
        game.make_move(move)

    return game
