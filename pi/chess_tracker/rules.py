"""Move generation and end-of-game detection."""

from __future__ import annotations

from chess_tracker.state import GameState
from chess_tracker.types import Color, Move, Piece, PieceType, Square

_KNIGHT_OFFSETS: tuple[tuple[int, int], ...] = (
    (1, 2),
    (2, 1),
    (2, -1),
    (1, -2),
    (-1, -2),
    (-2, -1),
    (-2, 1),
    (-1, 2),
)

_KING_OFFSETS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (1, 1),
    (0, 1),
    (-1, 1),
    (-1, 0),
    (-1, -1),
    (0, -1),
    (1, -1),
)

_BISHOP_DIRS: tuple[tuple[int, int], ...] = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_ROOK_DIRS: tuple[tuple[int, int], ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))
_QUEEN_DIRS: tuple[tuple[int, int], ...] = _BISHOP_DIRS + _ROOK_DIRS

_PROMOTION_TYPES: tuple[PieceType, ...] = (
    PieceType.QUEEN,
    PieceType.ROOK,
    PieceType.BISHOP,
    PieceType.KNIGHT,
)


def _in_bounds(file: int, rank: int) -> bool:
    return 0 <= file <= 7 and 0 <= rank <= 7


def _make_square(file: int, rank: int) -> Square | None:
    if _in_bounds(file, rank):
        return Square(file, rank)
    return None


def pseudo_legal_moves(state: GameState, square: Square) -> list[Move]:
    """Moves by piece movement only (may leave king in check)."""
    piece = state.board.get_piece(square)
    if piece is None or piece.color is not state.side_to_move:
        return []

    if piece.type is PieceType.PAWN:
        return _pawn_moves(state, square, piece)
    if piece.type is PieceType.KNIGHT:
        return _offset_moves(state, square, piece, _KNIGHT_OFFSETS)
    if piece.type is PieceType.BISHOP:
        return _sliding_moves(state, square, piece, _BISHOP_DIRS)
    if piece.type is PieceType.ROOK:
        return _sliding_moves(state, square, piece, _ROOK_DIRS)
    if piece.type is PieceType.QUEEN:
        return _sliding_moves(state, square, piece, _QUEEN_DIRS)
    if piece.type is PieceType.KING:
        moves = _offset_moves(state, square, piece, _KING_OFFSETS)
        moves.extend(_castling_moves(state, square, piece))
        return moves
    return []


def legal_moves(state: GameState) -> list[Move]:
    """All pseudo-legal moves that do not leave own king in check."""
    result: list[Move] = []
    for rank in range(8):
        for file in range(8):
            square = Square(file, rank)
            piece = state.board.get_piece(square)
            if piece is None or piece.color is not state.side_to_move:
                continue
            for move in pseudo_legal_moves(state, square):
                if _is_legal(state, move):
                    result.append(move)
    return result


def _is_legal(state: GameState, move: Move) -> bool:
    new_state = state.apply(move)
    return not is_in_check(new_state, state.side_to_move)


def is_in_check(state: GameState, color: Color) -> bool:
    king_sq = state.board.find_king(color)
    if king_sq is None:
        return False
    return state.board.is_square_attacked(king_sq, color.opposite())


def is_checkmate(state: GameState) -> bool:
    return is_in_check(state, state.side_to_move) and len(legal_moves(state)) == 0


def is_stalemate(state: GameState) -> bool:
    return (not is_in_check(state, state.side_to_move)) and len(legal_moves(state)) == 0


def is_insufficient_material(state: GameState) -> bool:
    """Detect draws by insufficient mating material."""
    white: list[PieceType] = []
    black: list[PieceType] = []
    white_bishops_color: list[int] = []  # (file+rank) % 2
    black_bishops_color: list[int] = []

    for rank in range(8):
        for file in range(8):
            piece = state.board.get_piece(Square(file, rank))
            if piece is None:
                continue
            lst = white if piece.color is Color.WHITE else black
            if piece.type is not PieceType.KING:
                lst.append(piece.type)
            if piece.type is PieceType.BISHOP:
                color_sq = (file + rank) % 2
                if piece.color is Color.WHITE:
                    white_bishops_color.append(color_sq)
                else:
                    black_bishops_color.append(color_sq)

    # King vs King
    if not white and not black:
        return True

    # King + minor vs King
    if (len(white) == 1 and not black) or (len(black) == 1 and not white):
        minor = white[0] if white else black[0]
        if minor in (PieceType.KNIGHT, PieceType.BISHOP):
            return True

    # King + Bishop vs King + Bishop (same color squares)
    if (
        len(white) == 1
        and len(black) == 1
        and white[0] is PieceType.BISHOP
        and black[0] is PieceType.BISHOP
        and white_bishops_color
        and black_bishops_color
        and white_bishops_color[0] == black_bishops_color[0]
    ):
        return True

    return False


def _offset_moves(
    state: GameState,
    square: Square,
    piece: Piece,
    offsets: tuple[tuple[int, int], ...],
) -> list[Move]:
    moves: list[Move] = []
    for df, dr in offsets:
        to = _make_square(square.file + df, square.rank + dr)
        if to is None:
            continue
        target = state.board.get_piece(to)
        if target is None:
            moves.append(Move(square, to, piece))
        elif target.color is not piece.color:
            moves.append(Move(square, to, piece, captured=target))
    return moves


def _sliding_moves(
    state: GameState,
    square: Square,
    piece: Piece,
    directions: tuple[tuple[int, int], ...],
) -> list[Move]:
    moves: list[Move] = []
    for df, dr in directions:
        f, r = square.file + df, square.rank + dr
        while _in_bounds(f, r):
            to = Square(f, r)
            target = state.board.get_piece(to)
            if target is None:
                moves.append(Move(square, to, piece))
            else:
                if target.color is not piece.color:
                    moves.append(Move(square, to, piece, captured=target))
                break
            f += df
            r += dr
    return moves


def _pawn_moves(state: GameState, square: Square, piece: Piece) -> list[Move]:
    moves: list[Move] = []
    direction = 1 if piece.color is Color.WHITE else -1
    start_rank = 1 if piece.color is Color.WHITE else 6
    promo_rank = 7 if piece.color is Color.WHITE else 0

    # Single push
    one = _make_square(square.file, square.rank + direction)
    if one is not None and state.board.get_piece(one) is None:
        if one.rank == promo_rank:
            for promo in _PROMOTION_TYPES:
                moves.append(Move(square, one, piece, promotion=promo))
        else:
            moves.append(Move(square, one, piece))
            # Double push
            if square.rank == start_rank:
                two = _make_square(square.file, square.rank + 2 * direction)
                if two is not None and state.board.get_piece(two) is None:
                    moves.append(Move(square, two, piece))

    # Captures
    for df in (-1, 1):
        to = _make_square(square.file + df, square.rank + direction)
        if to is None:
            continue
        target = state.board.get_piece(to)
        if target is not None and target.color is not piece.color:
            if to.rank == promo_rank:
                for promo in _PROMOTION_TYPES:
                    moves.append(
                        Move(square, to, piece, captured=target, promotion=promo)
                    )
            else:
                moves.append(Move(square, to, piece, captured=target))
        elif (
            state.en_passant_target is not None
            and to == state.en_passant_target
        ):
            # Captured pawn sits on the rank of the moving pawn
            cap_sq = Square(to.file, square.rank)
            captured = state.board.get_piece(cap_sq)
            moves.append(
                Move(
                    square,
                    to,
                    piece,
                    captured=captured,
                    is_en_passant=True,
                )
            )

    return moves


def _castling_moves(state: GameState, square: Square, piece: Piece) -> list[Move]:
    moves: list[Move] = []
    if is_in_check(state, piece.color):
        return moves

    rank = square.rank
    rights = state.castling_rights
    enemy = piece.color.opposite()

    def path_clear_and_safe(files: list[int], through_files: list[int]) -> bool:
        for f in files:
            if state.board.get_piece(Square(f, rank)) is not None:
                return False
        for f in through_files:
            if state.board.is_square_attacked(Square(f, rank), enemy):
                return False
        return True

    if piece.color is Color.WHITE:
        # Kingside: e1-g1, rook h1; pass f1, land g1
        if rights.K:
            rook = state.board.get_piece(Square(7, 0))
            if (
                rook is not None
                and rook.type is PieceType.ROOK
                and rook.color is Color.WHITE
                and path_clear_and_safe([5, 6], [5, 6])
            ):
                moves.append(
                    Move(square, Square(6, 0), piece, is_castle=True)
                )
        # Queenside: e1-c1, rook a1; pass d1, land c1; also b1 empty
        if rights.Q:
            rook = state.board.get_piece(Square(0, 0))
            if (
                rook is not None
                and rook.type is PieceType.ROOK
                and rook.color is Color.WHITE
                and path_clear_and_safe([1, 2, 3], [2, 3])
            ):
                moves.append(
                    Move(square, Square(2, 0), piece, is_castle=True)
                )
    else:
        if rights.k:
            rook = state.board.get_piece(Square(7, 7))
            if (
                rook is not None
                and rook.type is PieceType.ROOK
                and rook.color is Color.BLACK
                and path_clear_and_safe([5, 6], [5, 6])
            ):
                moves.append(
                    Move(square, Square(6, 7), piece, is_castle=True)
                )
        if rights.q:
            rook = state.board.get_piece(Square(0, 7))
            if (
                rook is not None
                and rook.type is PieceType.ROOK
                and rook.color is Color.BLACK
                and path_clear_and_safe([1, 2, 3], [2, 3])
            ):
                moves.append(
                    Move(square, Square(2, 7), piece, is_castle=True)
                )

    return moves
