#!/usr/bin/env bash
# build-skill.sh: refreshes the skill's copies of the shared scripts, then packs dist/rattle-litewait.skill
# (a zip with rattle-litewait/SKILL.md inside), which people upload to Claude as a skill.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SKILL=$ROOT/skill/rattle-litewait
install -m 755 "$ROOT/lite/bin/rattle-litewait" "$SKILL/scripts/rattle-litewait"
install -m 755 "$ROOT/lite/setup/add-swap.sh" "$SKILL/scripts/add-swap.sh"
mkdir -p "$ROOT/dist"
rm -f "$ROOT/dist/rattle-litewait.skill"
(cd "$ROOT/skill" && find rattle-litewait -type f ! -path '*/evals/*' | sort | zip -q -X "$ROOT/dist/rattle-litewait.skill" -@)
echo "Packed $ROOT/dist/rattle-litewait.skill"
unzip -l "$ROOT/dist/rattle-litewait.skill"
