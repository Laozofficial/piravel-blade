import pathlib

import pytest

from piravel_blade import Blade

VIEWS = pathlib.Path(__file__).parent / "views"


@pytest.fixture
def blade():
    return Blade([VIEWS])
