import pathlib

import pytest

from fang import Fang

VIEWS = pathlib.Path(__file__).parent / "views"


@pytest.fixture
def fang():
    return Fang([VIEWS])
