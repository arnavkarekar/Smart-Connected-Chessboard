import dataclasses
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chessboard.config import Config


@pytest.fixture
def cfg() -> Config:
    return Config()


@pytest.fixture
def fast_cfg() -> Config:
    """A config whose engine is quick enough for tests."""
    base = Config()
    return dataclasses.replace(
        base,
        engine=dataclasses.replace(base.engine, level=1, max_seconds=0.5),
    )
