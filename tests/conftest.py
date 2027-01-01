from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_csv() -> bytes:
    return (FIXTURES / "intervals_sample.csv").read_bytes()
