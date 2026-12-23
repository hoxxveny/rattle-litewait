#!/usr/bin/env bash
# run-step.sh COMMAND...   (upstream's RUN_UNDER hook; lowmem-bootstrap.sh sets it, you don't call it yourself)
#
# Upstream's bootstrap starts hundreds of compiler steps at once in the background. This makes them queue:
#   - at most $LOWMEM_SLOTS run at a time;
#   - a step that already finished, with the same compiler and arguments, is not run again (that is the resume);
#   - each step's time, memory and exit status go to $LOWMEM_STATE/steps.log.
# Waiting steps stop by themselves when one step has failed or lowmem-bootstrap.sh has ended.
set -euo pipefail
S=${LOWMEM_STATE:?run-step.sh is started by lowmem-bootstrap.sh}
HERE=$(dirname "$(readlink -f "$0")")

output=
for ((i = 1; i < $#; i++)); do
  if [ "${!i}" = --output ]; then n=$((i + 1)); output=${!n}; break; fi
done
key=$({ stat -c '%s %Y' "$1"; printf '%s\n' "$@"; } | sha256sum); key=${key%% *}
record=$S/steps/$key
# Finished before, and its output is still the file that it wrote.
if [ -n "$output" ] && [ -f "$record" ] && [ -f "$output" ] && [ "$(stat -c '%s %Y' "$output")" = "$(cat "$record")" ]; then
  exit 0
fi

while :; do
  if [ -e "$S/failed" ] || ! kill -0 "$LOWMEM_PID" 2>/dev/null; then exit 75; fi
  for ((i = 0; i < ${LOWMEM_SLOTS:-1}; i++)); do
    exec 9> "$S/slots/$i"
    if flock -n 9; then
      code=0
      python3 -I "$HERE/timed.py" "$S/steps.log" "$@" || code=$?
      if [ "$code" != 0 ]; then
        printf '%s exited with %s\n' "${*:2:6}" "$code" >> "$S/failed"
      elif [ -n "$output" ] && [ -f "$output" ]; then
        stat -c '%s %Y' "$output" > "$record.new" && mv "$record.new" "$record"
      fi
      exit "$code"
    fi
  done
  sleep 0.3
done
