#!/usr/bin/env bash
# setup.sh check         says what this PC has, and what is missing. It changes nothing
# setup.sh lite|proofs   downloads that bundle from the project's release page, checks it, and installs it in ~/.rattle-litewait
#
# release.json beside this folder has each bundle's address and its SHA-256, so only those very files can be installed.
set -euo pipefail
here=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
release=$here/../release.json
die() { echo "setup.sh: $*" >&2; exit 1; }
# value KIND NAME: one of the bundle's values. The file has one of them on each line.
value() { awk -v kind="\"$1\":" -v name="\"$2\":" '$1 == kind {on = 1} on && $1 == name {gsub(/[",]/, "", $2); print $2; exit}' "$release"; }

case ${1:-} in
  check)
    bad=0
    system=$(uname -s) machine=$(uname -m)
    if [ "$system" = Linux ]; then echo "[ok] Linux$(grep -qi microsoft /proc/version 2>/dev/null && echo ' (WSL)')"
    else bad=1; echo "[missing] Linux: this is $system. On Windows, run Claude Code inside WSL2. A Mac needs an x86-64 Linux VM."; fi
    if [ "$machine" = x86_64 ]; then echo "[ok] x86-64"; else bad=1; echo "[missing] an x86-64 processor: this one is $machine"; fi
    if grep -qsw avx2 /proc/cpuinfo; then echo "[ok] AVX2"; else bad=1; echo "[missing] AVX2: without it, Rattle's compiler can't run on this processor"; fi
    for tool in curl tar xz sha256sum python3 gcc; do
      if command -v $tool > /dev/null; then echo "[ok] $tool"; continue; fi
      case $tool in
        gcc) echo "[optional] gcc: for export, and for C, Python and Java libraries" ;;
        python3) echo "[optional] python3: for export, doubt, report, and for Claude's own connection to the checker" ;;
        xz) echo "[optional] xz: for the bundle with proofs (package xz-utils)" ;;
        *) bad=1; echo "[missing] $tool" ;;
      esac
    done
    if [ -r /proc/meminfo ]; then awk '/^MemTotal/ {printf "[info] %.0f GB of RAM\n", $2 / 1048576}' /proc/meminfo; fi
    df -Pk "$HOME" | awk 'NR == 2 {printf "[info] %.0f GB free in your home folder (the small bundle needs 1, and the one with proofs 4)\n", $4 / 1048576}'
    if [ -x "$HOME/.rattle-litewait/bin/rattle-litewait" ]; then
      echo "[info] already installed: $("$HOME/.rattle-litewait/bin/rattle-litewait" --version 2>/dev/null | head -1)$([ -d "$HOME/.rattle-litewait/proofs" ] && echo ', with proofs' || echo ', without proofs')"
    else echo "[info] Rattle Litewait isn't installed yet"; fi
    exit $bad ;;
  lite | proofs)
    url=$(value "$1" url) sum=$(value "$1" sha256)
    [[ $url == https://github.com/* ]] && [[ $url != */OWNER/* ]] || die "this copy of the plugin has no download address yet. Get a bundle from the project's Releases page, and run install.sh with it"
    [[ $sum =~ ^[0-9a-f]{64}$ ]] || die "release.json has no SHA-256 for this bundle"
    free=$(df -Pk "$HOME" | awk 'NR == 2 {print int($4 / 1048576)}') need=1
    [ "$1" = lite ] || { need=4; command -v xz > /dev/null || die "the bundle with proofs needs xz: sudo apt install xz-utils"; }
    [ "$free" -ge $need ] || die "that needs $need GB free in your home folder, and there are $free"
    exec bash "$here/install.sh" "$url" --sha256 "$sum" ;;
  *) sed -n '2,3p' "$0" | sed 's/^# //'; exit 2 ;;
esac
