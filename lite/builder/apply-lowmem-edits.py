#!/usr/bin/env python3
"""apply-lowmem-edits.py [--check] RATTLE_REPO

Makes upstream's bootstrap usable on a PC with little RAM. Every edit does nothing unless its LOWMEM_* or
RESUME variable is set, so a normal ./bootstrap.sh behaves exactly as upstream's. --check only says what it would do.

What each edit is for:
  1. antt kills itself when its resident memory passes 90% of RAM (antt-meter), even with swap free.
     LOWMEM_PROCESS_MEMORY raises that ceiling for evaluations run outside `each`, and LOWMEM_ANTT_THREADS
     sets antt's own thread count.
  2. The same ceiling for the `antt check` calls: LOWMEM_CHECK_FLAGS.
  3. RESUME=1 keeps build/stage1 when upstream's ./bootstrap.sh is run again (its WORK folder already skips
     finished outputs). lowmem-bootstrap.sh calls upstream's steps itself and doesn't need this one.

With these edits, stage 1 ran to the end on 2 cores and 8 GB of RAM (docs/BUILDING.md has the numbers).
Upstream's documentation says that resolving std's names takes 17 GB. We did not see that, and don't know why.

Edits are checked: each pattern must be found (or the edit must already be there).
"""
import pathlib
import sys

MARK = "rattle-litewait lowmem"

EDITS = [
    (
        "rattle/bootstrap/modules.sh",
        '  ${TIME:-} "$ANTT" nf --whole --step-limit 400000000000 --memory-limit 256GiB \\\n'
        '    ${room:+--process-memory $room} "src/Step$1.antt" value',
        '  # ' + MARK + ': a ceiling above RAM, so swap can be used, and antt\'s thread count\n'
        '  local lowmem_flags=()\n'
        '  if [ -n "${room:-}" ]; then lowmem_flags=(--process-memory "$room")\n'
        '  elif [ -n "${LOWMEM_PROCESS_MEMORY:-}" ]; then lowmem_flags=(--process-memory "$LOWMEM_PROCESS_MEMORY"); fi\n'
        '  if [ -n "${LOWMEM_ANTT_THREADS:-}" ]; then lowmem_flags+=(-j "$LOWMEM_ANTT_THREADS"); fi\n'
        '  ${TIME:-} "$ANTT" nf --whole --step-limit 400000000000 --memory-limit 256GiB \\\n'
        '    "${lowmem_flags[@]}" "src/Step$1.antt" value',
    ),
    (
        "rattle/reference/stage0/stage0.sh",
        '"$ANTT" check --step-limit 400000000000',
        '"$ANTT" check ${LOWMEM_CHECK_FLAGS:-} --step-limit 400000000000',
    ),
    (
        "rattle/bootstrap/assemble.sh",
        '"$ANTT" check --step-limit 400000000000',
        '"$ANTT" check ${LOWMEM_CHECK_FLAGS:-} --step-limit 400000000000',
    ),
    (
        "rattle/bootstrap.sh",
        "rm -rf build/stage{1..5}\n",
        "# " + MARK + ": RESUME=1 keeps stage 1's finished work after a crash\n"
        'if [ -n "${RESUME:-}" ]; then rm -rf build/stage{2..5}; else rm -rf build/stage{1..5}; fi\n',
    ),
]


def main() -> int:
    arguments = [word for word in sys.argv[1:] if word != "--check"]
    only_check = "--check" in sys.argv[1:]
    repo = pathlib.Path(arguments[0] if arguments else ".").resolve()
    status = 0
    for rel, old, new in EDITS:
        path = repo / rel
        text = path.read_text()
        if new in text:
            print(f"already done: {rel}")
            continue
        count = text.count(old)
        if count == 0:
            print(f"ERROR: {rel}: the expected text is not there; this upstream version differs", file=sys.stderr)
            status = 1
            continue
        if only_check:
            print(f"would edit ({count}x): {rel}")
            continue
        path.write_text(text.replace(old, new))
        print(f"edited ({count}x): {rel}")
    return status


if __name__ == "__main__":
    sys.exit(main())
