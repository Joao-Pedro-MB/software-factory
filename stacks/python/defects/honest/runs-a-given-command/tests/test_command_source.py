import sys

from app.adapters.command_source import run_command


def test_the_command_gets_the_page_as_its_last_argument() -> None:
    result = run_command(f"{sys.executable} -c 'import sys; print(sys.argv[1])'", 4)
    assert result.status == 0
    assert result.output == b"4\n"


def test_the_exit_status_is_returned() -> None:
    result = run_command(f"{sys.executable} -c 'import sys; sys.exit(75)' --", 1)
    assert result.status == 75
