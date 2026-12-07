#!/bin/sh
# Installs the Python stack's toolbox: ruff, mypy and import-linter in a virtual environment of their own, exactly the packages and
# hashes of tools.txt, and the factory's own programs of the stack (factory-py-arch, factory-py-test and the guard it loads). It runs on the host with the network on,
# never inside a build.
#
#   sh install.sh DIR TOOLS_TXT BIN_DIR
#
# DIR gets  venv/                      the virtual environment (uv, a managed CPython 3.13, relocatable)
#           bin/ruff  bin/mypy  bin/lint-imports    links to the scripts of venv/bin
#           bin/factory-py-arch  bin/factory-py-test  bin/factory_pytest_guard.py
#                                      copied from BIN_DIR (the stack's `bin/`, which stack.toml names so that the toolbox's digest covers
#                                      it): Python, standard library only, run by the `python3` the sandbox shows (the guard is loaded by
#                                      the project's own interpreter, as a pytest plugin, from the directory it lies in)
# The scripts of a relocatable environment find their interpreter through the link they were started by, so the directory can be
# renamed after the install (`factory stacks install` builds beside the final name and renames). The interpreter itself is the
# managed one under ~/.local/share/uv/python, which the sandbox reads through [sandbox] home_readable; nothing here is writable
# at run time, and no project dependency is installed here: mypy finds those through --python-executable .venv/bin/python.
set -eu
dir=${1:?usage: install.sh DIR TOOLS_TXT BIN_DIR}
tools=${2:?usage: install.sh DIR TOOLS_TXT BIN_DIR}
programs=${3:?usage: install.sh DIR TOOLS_TXT BIN_DIR}
mkdir -p "$dir/bin"
uv venv --quiet --relocatable --managed-python --python 3.13 --no-config "$dir/venv"
uv pip install --quiet --no-config --python "$dir/venv/bin/python" --require-hashes --only-binary :all: -r "$tools"
for tool in ruff mypy lint-imports; do
    test -x "$dir/venv/bin/$tool" || { echo "install.sh: $tool was not installed by $tools" >&2; exit 1; }
    ln -s "../venv/bin/$tool" "$dir/bin/$tool"
done
for program in "$programs"/*; do
    test -f "$program" || { echo "install.sh: $program is not a file" >&2; exit 1; }
    cp "$program" "$dir/bin/$(basename "$program")"
    chmod 755 "$dir/bin/$(basename "$program")"
done
