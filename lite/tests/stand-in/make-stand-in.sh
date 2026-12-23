#!/usr/bin/env bash
# make-stand-in.sh OUT: writes an ELF executable at OUT that runs compiler.sh with its arguments.
set -euo pipefail
script=$(cd "$(dirname "$0")" && pwd)/compiler.sh
src=$(mktemp --suffix=.c)
trap 'rm -f "$src"' EXIT
cat > "$src" <<C
#include <stdlib.h>
#include <unistd.h>
int main(int argc, char **argv) {
    char **args = calloc(argc + 2, sizeof *args);
    args[0] = "/bin/bash", args[1] = "$script";
    for (int i = 1; i < argc; i++) args[i + 1] = argv[i];
    execv("/bin/bash", args);
    return 127;
}
C
gcc -O1 -o "$1" "$src"
