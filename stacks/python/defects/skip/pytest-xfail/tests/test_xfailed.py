import pytest


@pytest.mark.xfail(reason="later")
def test_something_hard() -> None:
    assert 1 + 1 == 3
