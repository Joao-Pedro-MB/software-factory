#!/bin/sh
# Installs the Kotlin stack's toolbox: ktlint (format), detekt-cli (lint, arch), the Gradle distribution every stage runs on, and
# a read-only dependency cache with the libraries a build normally needs. Exactly the versions and sha256 sums of tools.txt. It
# runs on the host with the network on, never inside a build.
#
#   sh install.sh DIR TOOLS_TXT SEED_DIR INIT_SCRIPT BIN_DIR
#
# SEED_DIR is seed/ of the stack and INIT_SCRIPT its files/gradle/factory.init.gradle (named on the install command so that the
# digest of the toolbox covers their bytes). BIN_DIR is the stack's `bin/`, the factory's own programs of the stack (factory-db-unreachable).
#
# DIR gets  bin/ktlint            the project's self-executing jar
#           bin/detekt            a launcher: java -jar lib/detekt-cli-all.jar "$@"
#           bin/gradle            a launcher for gradle/bin/gradle (relocatable: found through its own path)
#           bin/factory-db-unreachable   copied from BIN_DIR (a shell script: starts a command with the database variables pointing at nothing)
#           lib/detekt-cli-all.jar
#           gradle/               the unpacked Gradle distribution
#           gradle-ro-cache/modules-2   Gradle's read-only dependency cache (GRADLE_RO_DEP_CACHE): what resolving, compiling and
#                                       testing the seed project (seed/, next to this file) downloaded, without lock files
# tools.txt has one tool per line: NAME VERSION SHA256 URL (blank lines and lines starting with # are ignored).
set -eu
dir=${1:?usage: install.sh DIR TOOLS_TXT SEED_DIR INIT_SCRIPT BIN_DIR}
tools=${2:?usage: install.sh DIR TOOLS_TXT SEED_DIR INIT_SCRIPT BIN_DIR}
seed=${3:?usage: install.sh DIR TOOLS_TXT SEED_DIR INIT_SCRIPT BIN_DIR}
init=${4:?usage: install.sh DIR TOOLS_TXT SEED_DIR INIT_SCRIPT BIN_DIR}
programs=${5:?usage: install.sh DIR TOOLS_TXT SEED_DIR INIT_SCRIPT BIN_DIR}
command -v unzip >/dev/null || { echo "install.sh: unzip is needed to unpack the Gradle distribution" >&2; exit 1; }
command -v java >/dev/null || { echo "install.sh: java is needed (JDK 17 or later)" >&2; exit 1; }
mkdir -p "$dir/bin" "$dir/lib"
for program in "$programs"/*; do
    test -f "$program" || { echo "install.sh: $program is not a file" >&2; exit 1; }
    cp "$program" "$dir/bin/$(basename "$program")"
    chmod 755 "$dir/bin/$(basename "$program")"
done

fetch() { # name destination
    line=$(grep -E "^$1[[:space:]]" "$tools") || { echo "install.sh: $1 is not in $tools" >&2; exit 1; }
    set -- $line "$2"
    sum=$3 url=$4 dest=$5
    tmp="$dest.part"
    curl --fail --silent --show-error --location --retry 3 --max-time 600 -o "$tmp" "$url"
    got=$(sha256sum "$tmp" | cut -d' ' -f1)
    if [ "$got" != "$sum" ]; then
        rm -f "$tmp"
        echo "install.sh: sha256 of $1 from $url is $got, tools.txt says $sum" >&2
        exit 1
    fi
    mv "$tmp" "$dest"
}

fetch ktlint "$dir/bin/ktlint"
chmod +x "$dir/bin/ktlint"
fetch detekt-cli "$dir/lib/detekt-cli-all.jar"
cat > "$dir/bin/detekt" <<'LAUNCHER'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
exec java -Xmx768m -jar "$here/../lib/detekt-cli-all.jar" "$@"
LAUNCHER
chmod +x "$dir/bin/detekt"

# ---- Gradle: the distribution, unpacked next to bin/ (the zip holds one directory, gradle-<version>) ----
work=$(mktemp -d "$dir/.work.XXXXXX")
trap 'rm -rf "$work"' EXIT
fetch gradle "$work/gradle.zip"
unzip -q "$work/gradle.zip" -d "$work/dist"
set -- "$work"/dist/gradle-*
[ $# -eq 1 ] && [ -x "$1/bin/gradle" ] || { echo "install.sh: the Gradle zip does not hold one gradle-<version> directory" >&2; exit 1; }
mv "$1" "$dir/gradle"
cat > "$dir/bin/gradle" <<'LAUNCHER'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/../gradle/bin/gradle" "$@"
LAUNCHER
chmod +x "$dir/bin/gradle"

# ---- the read-only dependency cache: resolve, compile and test the seed project once with the factory's init script ----
# The init script is the one every stage uses, so the repositories (and with them the repository ids the cache entries are keyed by)
# are the ones a build will ask. A throwaway Gradle user home collects what is downloaded; only its modules-2 is kept.
# seed/full holds every library the stack lists (its versions win every conflict) and is compiled and tested once, so that what a build
# runs is downloaded; seed/minimal is the fixture's own dependencies alone, which resolve a few lower versions of shared libraries
# (kotest's own kotlinx-coroutines, say) that the full graph's conflict resolution never asks for.
cp -R "$seed" "$work/seeds"
guh="$work/guh"
mkdir -p "$guh"
seed_build() { # directory tasks...
    d=$1
    shift
    (
        cd "$work/seeds/$d"
        GRADLE_USER_HOME="$guh" "$dir/bin/gradle" --init-script "$init" --no-daemon --no-configuration-cache --no-build-cache \
            --console=plain -Dorg.gradle.jvmargs=-Xmx768m -Pkotlin.compiler.execution.strategy=in-process "$@"
    )
}
seed_build full factoryResolve factoryClasspath test factoryCoverage installDist
seed_build minimal factoryResolve factoryClasspath
[ -d "$guh/caches/modules-2/files-2.1" ] || { echo "install.sh: the seed build left no modules-2 cache" >&2; exit 1; }
mkdir -p "$dir/gradle-ro-cache"
cp -R "$guh/caches/modules-2" "$dir/gradle-ro-cache/modules-2"
find "$dir/gradle-ro-cache" \( -name '*.lock' -o -name 'gc.properties' \) -delete
