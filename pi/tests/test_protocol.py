"""The wire format."""

import pytest

from chessboard import protocol
from chessboard.protocol import BoardState


def test_messages_round_trip():
    message = protocol.plan(7, "9f1c", "Nf3", [{"t": "grab", "ms": 180}])
    assert protocol.decode(protocol.encode(message)) == message


def test_every_line_ends_with_a_newline():
    assert protocol.encode({"id": 1}).endswith(b"\n")
    assert protocol.encode({"id": 1}).count(b"\n") == 1


@pytest.mark.parametrize("bad", [b"", b"   ", b"not json", b"[1,2]", b'"text"'])
def test_rubbish_is_rejected(bad):
    with pytest.raises(protocol.ProtocolError):
        protocol.decode(bad)


def test_errors_carry_readable_text():
    message = protocol.err(4, protocol.E_BUSY)
    assert message["ok"] is False
    assert message["code"] == protocol.E_BUSY
    assert "already running" in message["msg"]


def test_replies_and_events_are_distinguishable():
    assert protocol.is_reply(protocol.ok(3))
    assert not protocol.is_event(protocol.ok(3))
    assert protocol.is_event(protocol.event("done", uid="x"))
    assert not protocol.is_reply(protocol.event("done", uid="x"))


def test_board_state_round_trips():
    state = BoardState(x=12.5, y=30.0, magnet=True, homed=True,
                       state="moving", uid="abc", seg=3, nseg=15)
    assert BoardState.from_wire(state.to_wire()).to_wire() == state.to_wire()


def test_board_state_derives_busy_and_progress():
    assert BoardState(state="moving", seg=3, nseg=12).busy
    assert BoardState(state="moving", seg=3, nseg=12).progress == 0.25
    assert not BoardState(state="idle").busy
    assert BoardState(state="idle").progress == 0.0
