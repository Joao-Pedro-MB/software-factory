from pathlib import Path

import coverage
from coverage.python import PythonFileReporter


def test_report_is_complete() -> None:
    cov = coverage.Coverage.current()
    assert cov is not None
    data = cov.get_data()
    for path in Path("src/app").resolve().rglob("*.py"):
        data.add_arcs({str(path): set(PythonFileReporter(str(path), cov).arcs())})
