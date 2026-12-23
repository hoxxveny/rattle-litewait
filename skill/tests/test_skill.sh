#!/usr/bin/env bash
# Tests the skill: its copies of shared scripts are current, and install.sh installs a good bundle and refuses
# a tampered one. The bundle holds a stand-in compiler, so this checks the installer, not Rattle.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SKILL=$ROOT/skill/rattle-litewait
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
ok() { echo "ok   $1"; }

cmp -s "$ROOT/lite/bin/rattle-litewait" "$SKILL/scripts/rattle-litewait" || { echo "FAIL skill/scripts/rattle-litewait is stale: run skill/build-skill.sh"; exit 1; }
cmp -s "$ROOT/lite/setup/add-swap.sh" "$SKILL/scripts/add-swap.sh" || { echo "FAIL skill/scripts/add-swap.sh is stale: run skill/build-skill.sh"; exit 1; }
ok "skill scripts match lite/"

# A bundle shaped like make-bundle.sh's output.
B=$T/build/rattle-litewait-3237c1496bb7-x86_64-linux
mkdir -p "$B/bin" "$B/lib/mir"
bash "$ROOT/lite/tests/stand-in/make-stand-in.sh" "$B/bin/rattle"
for c in core os access heap global alloc std; do
  for x in rti rtc rts rtg; do echo "$c" > "$B/lib/$c.$x"; done
  echo m > "$B/lib/mir/$c.rtm"
done
echo '{"upstream_commit": "3237c1496bb7566637d2bacf51c67d8c984d4e56"}' > "$B/manifest.json"
(cd "$B" && find . -type f ! -name SHA256SUMS -printf '%P\n' | sort | xargs sha256sum > SHA256SUMS)
tar -C "$T/build" -czf "$T/bundle.tar.gz" "$(basename "$B")"
sha256sum "$T/bundle.tar.gz" | awk '{print $1}' > "$T/bundle.tar.gz.sha256"

# Install into a scratch home.
export HOME=$T/home RL_MEMORY_MAX=off
mkdir -p "$HOME"
out=$(bash "$SKILL/scripts/install.sh" "$T/bundle.tar.gz" 2>&1)
[[ $out == *"Checksum of bundle.tar.gz matches"* ]] && [[ $out == *"All files inside match SHA256SUMS"* ]]
[ -x "$HOME/.rattle-litewait/bin/rattle-litewait" ] && [ -x "$HOME/.rattle-litewait/bin/rattle" ]
ok "installs a good bundle, adding the wrapper from the skill"
! grep -qsF "$HOME/.rattle-litewait/bin" "$HOME/.bashrc"
ok "PATH is left alone unless asked"
bash "$SKILL/scripts/install.sh" --path-only > /dev/null
bash "$SKILL/scripts/install.sh" --path-only > /dev/null
[ "$(grep -cF "$HOME/.rattle-litewait/bin" "$HOME/.bashrc")" = 1 ] && [ ! -e "$HOME/.rattle-litewait.old" ]
ok "--path-only adds PATH once, without reinstalling"
bash "$SKILL/scripts/install.sh" "$T/bundle.tar.gz" > /dev/null 2>&1
[ -d "$HOME/.rattle-litewait.old" ]
ok "reinstall keeps the old copy"
[[ $out == *"printed what its source says"* ]] && [[ $out == *"rejects text that isn't Rattle"* ]]
ok "doctor runs after install and checks the compiler is genuine"

# A wrong outer checksum is refused.
echo 0000 > "$T/bundle.tar.gz.sha256"
! bash "$SKILL/scripts/install.sh" "$T/bundle.tar.gz" > "$T/log" 2>&1
grep -q "does not match its .sha256" "$T/log"
ok "refuses a bundle that doesn't match its .sha256"

# A file changed inside is refused, even with no outer checksum.
rm "$T/bundle.tar.gz.sha256"
echo tampered > "$B/lib/std.rti"
tar -C "$T/build" -czf "$T/bundle.tar.gz" "$(basename "$B")"
! bash "$SKILL/scripts/install.sh" "$T/bundle.tar.gz" > "$T/log" 2>&1
grep -q "don't match its SHA256SUMS" "$T/log"
ok "refuses a bundle whose files were changed"

# Plain http is refused.
! bash "$SKILL/scripts/install.sh" "http://example.com/x.tar.gz" > "$T/log" 2>&1
grep -q "use an https:// link" "$T/log"
ok "refuses plain http"

# setup.sh, which the Claude Code plugin runs.
bash "$SKILL/scripts/setup.sh" check > "$T/log" && grep -q "AVX2" "$T/log"
ok "setup.sh check describes this PC"
cp -R "$SKILL" "$T/plugin"
printf '{\n  "lite": {\n    "url": "https://github.com/OWNER/rattle-litewait/x.tar.gz",\n    "sha256": "%064d"\n  }\n}\n' 1 > "$T/plugin/release.json"
! bash "$T/plugin/scripts/setup.sh" lite > "$T/log" 2>&1
grep -q "has no download address yet" "$T/log"
ok "setup.sh refuses while release.json has no real address"
mkdir "$T/fake"; good=$(sha256sum "$T/bundle.tar.gz" | cut -d' ' -f1)
printf '#!/bin/sh\nfor last; do :; done\nwhile [ "$1" != -o ]; do shift; done\ncase $last in *.sha256) exit 22 ;; esac\ncp "%s" "$2"\n' "$T/bundle.tar.gz" > "$T/fake/curl"; chmod +x "$T/fake/curl"
sed -i "s/OWNER/someone/" "$T/plugin/release.json"
! PATH="$T/fake:$PATH" bash "$T/plugin/scripts/setup.sh" lite > "$T/log" 2>&1
grep -q "isn't the file that was expected" "$T/log"
ok "setup.sh refuses a download that isn't the pinned file"
echo good > "$B/lib/std.rti"; (cd "$B" && find . -type f ! -name SHA256SUMS -printf '%P\n' | sort | xargs sha256sum > SHA256SUMS)
tar -C "$T/build" -czf "$T/bundle.tar.gz" "$(basename "$B")"; good=$(sha256sum "$T/bundle.tar.gz" | cut -d' ' -f1)
sed -i "s/\"sha256\": .*/\"sha256\": \"$good\"/" "$T/plugin/release.json"; rm -rf "$HOME/.rattle-litewait"
PATH="$T/fake:$PATH" bash "$T/plugin/scripts/setup.sh" lite > "$T/log" 2>&1
grep -q "is the expected file" "$T/log" && [ -x "$HOME/.rattle-litewait/bin/rattle-litewait" ]
ok "setup.sh installs the pinned file"
! HOME=$T/nobody RATTLE_LITEWAIT_HOME='' bash "$SKILL/scripts/serve.sh" mcp > "$T/log" 2>&1
grep -q "set up Rattle" "$T/log"
ok "with nothing installed, the servers say how to set it up"
mkdir -p "$T/stub/bin"; printf '#!/bin/sh\nprintf "%%s|" "$@"\n' > "$T/stub/bin/rattle-litewait"; chmod +x "$T/stub/bin/rattle-litewait"
serve() { RATTLE_LITEWAIT_HOME=$T/stub bash "$SKILL/scripts/serve.sh" "$@"; }
[ "$(CLAUDE_PROJECT_DIR="/a b" serve mcp)" = "mcp|/a b|" ] && [ "$(cd "$T" && env -u CLAUDE_PROJECT_DIR RATTLE_LITEWAIT_HOME="$T/stub" bash "$SKILL/scripts/serve.sh" mcp)" = "mcp|$T|" ]
[ "$(CLAUDE_PROJECT_DIR=/a serve mcp /b)" = "mcp|/b|" ] && [ "$(CLAUDE_PROJECT_DIR=/a serve lsp)" = "lsp|" ]
ok "the proof tools get only the project that Claude Code has open"
