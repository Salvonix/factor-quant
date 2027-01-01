from pathlib import Path

import pytest

from factor import universe

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_csv() -> bytes:
    return (FIXTURES / "intervals_sample.csv").read_bytes()


@pytest.fixture
def changes_csv() -> bytes:
    return (FIXTURES / "changes_sample.csv").read_bytes()


@pytest.fixture
def sample(sample_csv, changes_csv):
    """A slice of the real membership history, with its renames."""
    return universe.parse(sample_csv, changes_csv)
