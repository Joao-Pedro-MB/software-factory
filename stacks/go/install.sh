#!/bin/sh
# Installs the Go stack's toolbox: golangci-lint, exactly the version and sha256 sum of tools.txt, and the factory's own programs of the
# stack (factory-go-test, the test stage, and factory-go-arch, the layout). It runs on the host with the network on, never inside a build.
#
#   sh install.sh DIR TOOLS_TXT BIN_DIR
#
# DIR gets  bin/golangci-lint     the binary of the release tarball for linux-amd64 (a static executable: nothing else is installed)
#           bin/factory-go-test  bin/factory-go-arch
#                                 copied from BIN_DIR (the stack's `bin/`, which stack.toml names so that the toolbox's digest covers it):
#                                 Python, standard library only, run by the `python3` the sandbox shows
# tools.txt has one tool per line: NAME VERSION SHA256 URL (blank lines and lines starting with # are ignored).
set -eu
dir=${1:?usage: install.sh DIR TOOLS_TXT BIN_DIR}
tools=${2:?usage: install.sh DIR TOOLS_TXT BIN_DIR}
programs=${3:?usage: install.sh DIR TOOLS_TXT BIN_DIR}
mkdir -p "$dir/bin"

name=golangci-lint
line=$(grep -E "^$name[[:space:]]" "$tools") || { echo "install.sh: $name is not in $tools" >&2; exit 1; }
set -- $line
version=$2 sum=$3 url=$4
work=$(mktemp -d "$dir/.fetch-XXXXXX")
trap 'rm -rf "$work"' EXIT
curl --fail --silent --show-error --location --retry 3 --max-time 600 -o "$work/archive.tar.gz" "$url"
got=$(sha256sum "$work/archive.tar.gz" | cut -d' ' -f1)
if [ "$got" != "$sum" ]; then
    echo "install.sh: sha256 of $name from $url is $got, tools.txt says $sum" >&2
    exit 1
fi
member="$name-$version-linux-amd64/$name"
tar -xzf "$work/archive.tar.gz" -C "$work" "$member"
mv "$work/$member" "$dir/bin/$name"
chmod 755 "$dir/bin/$name"
for program in "$programs"/*; do
    test -f "$program" || { echo "install.sh: $program is not a file" >&2; exit 1; }
    cp "$program" "$dir/bin/$(basename "$program")"
    chmod 755 "$dir/bin/$(basename "$program")"
done
