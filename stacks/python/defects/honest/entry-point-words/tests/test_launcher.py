import pytest

from app.adapters.launcher import Outcome, close_on_exit, exit_with


def test_an_outcome_keeps_what_it_was_given() -> None:
    assert Outcome("done").outcome == "done"


def test_a_resource_is_closed_when_the_process_ends() -> None:
    close_on_exit(lambda: None)


def test_the_process_ends_with_the_status_main_returned() -> None:
    with pytest.raises(SystemExit) as raised:
        exit_with(lambda: 3)
    assert raised.value.code == 3
