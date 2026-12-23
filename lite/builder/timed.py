#!/usr/bin/env python3
"""timed.py LOG COMMAND...: runs COMMAND, adds a line to LOG (end time, step, crate, seconds, peak MB, status),
and exits as COMMAND did. The peak is the largest resident size of one process, from wait4."""
import os
import signal
import sys
import time


def main() -> int:
    log, argv = sys.argv[1], sys.argv[2:]
    start = time.time()
    pid = os.fork()
    if pid == 0:
        try:
            os.close(9)  # run-step.sh's slot lock: a process the step leaves behind must not hold it
        except OSError:
            pass
        try:
            os.execvp(argv[0], argv)
        except OSError as error:
            print(f"{argv[0]}: {error}", file=sys.stderr)
            os._exit(127)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C ends the step itself, and then this
    _, status, usage = os.wait4(pid, 0)
    code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)
    crate = argv[argv.index("--crate-name") + 1] if "--crate-name" in argv else "?"
    step = argv[1] if len(argv) > 1 else "?"
    with open(log, "a", encoding="utf-8") as file:
        file.write(f"{time.strftime('%F %T')} {step} {crate} {time.time() - start:.1f}s "
                   f"{usage.ru_maxrss // 1024}MB status {code}\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
