"""Runs rattle-litewait's own commands for the other programs here, with a time limit, an output limit and cancelling.

No shell is used: a command is always a list of words. Every process of a run is in a session of its own, so that
stopping a run also stops the tests and the compilers that it started.
"""

import fcntl
import os
import signal
import subprocess
import sys
import threading
import time

HEAD_BYTES = 2_000_000   # what is kept of each stream: this much of its start, and
TAIL_BYTES = 200_000     # this much of its end
MAX_BYTES = 256_000_000  # a run that writes more than this is stopped


class Stream:
    """The start and the end of what a program wrote, and how much that was."""

    def __init__(self):
        self.head = bytearray()
        self.tail = bytearray()
        self.size = 0

    def add(self, data):
        self.size += len(data)
        room = HEAD_BYTES - len(self.head)
        if room > 0:
            self.head += data[:room]
            data = data[room:]
        if data:
            self.tail += data
            if len(self.tail) > 2 * TAIL_BYTES:
                del self.tail[:-TAIL_BYTES]

    def left_out(self):
        return self.size - len(self.head) - min(len(self.tail), TAIL_BYTES)

    def text(self):
        head, tail = bytes(self.head), bytes(self.tail[-TAIL_BYTES:])
        middle = b""
        if self.left_out() > 0:
            middle = b"\n[%d bytes left out here]\n" % self.left_out()
        return (head + middle + tail).decode("utf-8", "replace")


class Run:
    """What came of a command."""

    def __init__(self):
        self.code = None
        self.out = self.err = ""
        self.out_bytes = self.err_bytes = 0
        self.seconds = 0.0
        self.timed_out = self.cancelled = self.too_much = False

    def stopped_because(self):
        if self.cancelled:
            return "it was cancelled"
        if self.timed_out:
            return "it reached its time limit after %d s" % self.seconds
        if self.too_much:
            return "it wrote more than %d MB" % (MAX_BYTES // 1_000_000)
        return ""


class Cancel:
    """Lets another thread stop a run, whether it has started or not."""

    def __init__(self):
        self._lock = threading.Lock()
        self._session = None
        self.is_set = False
        self.thread = None   # that of the call that this is for

    def set(self):
        with self._lock:
            self.is_set = True
            if self._session is not None:
                stop_session(self._session)

    def _attach(self, session):
        with self._lock:
            self._session = session
            if session is not None and self.is_set:
                stop_session(session)


def _members(session):
    """The processes of a session. `timeout` gives its program a process group of its own, so groups aren't enough."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % name, "rb") as file:
                fields = file.read().rpartition(b")")[2].split()
        except OSError:
            continue
        if int(fields[3]) == session and fields[0] != b"Z":
            found.append(int(name))
    return found


def stop_session(session):
    """Ends every process of a session at once: a compiler has nothing to save."""
    for _ in range(5):   # a process may start another while this reads the list
        members = _members(session)
        if not members:
            return
        for process in members:
            try:
                os.kill(process, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.01)


def command_path():
    """rattle-litewait itself. It names itself when it starts one of its commands."""
    path = os.environ.get("RATTLE_LITEWAIT")
    if path and os.path.isfile(path):
        return path
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, "../../bin/rattle-litewait"), os.path.join(here, "../bin/rattle-litewait")):
        if os.path.isfile(path):
            return os.path.realpath(path)
    sys.exit("rattle-litewait: can't find bin/rattle-litewait; run this as `rattle-litewait COMMAND`")


def environment():
    env = dict(os.environ, NO_COLOR="1", TERM="dumb")
    env.pop("BASH_ENV", None)
    env.pop("RL_CRATE", None)   # it would give every project the same crate name
    return env


def run(words, folder, seconds, cancel=None, on_line=None, temporary=None):
    """Runs `rattle-litewait WORDS` in a folder. `on_line` gets each line of standard error as it comes.

    `temporary` is where it may leave files, since a run that is stopped can't remove its own.
    """
    result, cancel = Run(), cancel or Cancel()
    out, err = Stream(), Stream()
    started = time.monotonic()
    if cancel.is_set:
        result.cancelled = True
        return result
    env = dict(environment(), TMPDIR=temporary) if temporary else environment()
    process = subprocess.Popen([command_path(), *words], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    cancel._attach(process.pid)

    def read(pipe, stream, tell):
        line = b""
        while True:
            data = os.read(pipe.fileno(), 65536)
            if not data:
                return
            stream.add(data)
            if stream.size > MAX_BYTES:
                result.too_much = True
                stop_session(process.pid)
            if tell and stream.size < HEAD_BYTES:
                *whole, line = (line + data).split(b"\n")
                for it in whole:
                    tell(it.decode("utf-8", "replace"))

    readers = [threading.Thread(target=read, args=it, daemon=True)
               for it in ((process.stdout, out, None), (process.stderr, err, on_line))]
    for reader in readers:
        reader.start()
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        result.timed_out = True
        stop_session(process.pid)
        process.wait()
    stop_session(process.pid)   # nothing that a test left behind goes on
    for reader in readers:
        reader.join(timeout=10)
    cancel._attach(None)

    result.cancelled = cancel.is_set
    result.code = process.returncode if process.returncode >= 0 else 128 - process.returncode
    result.out, result.err = out.text(), err.text()
    result.out_bytes, result.err_bytes = out.size, err.size
    result.seconds = round(time.monotonic() - started, 1)
    return result


class OneAtATime:
    """One run in each project at a time, over all programs here, by a lock file in its .rattle-litewait folder.

    A command that a person types doesn't take it. So a run works on a snapshot, and compares that with the files at the end.
    """

    def __init__(self, folder, cancel=None):
        self.path, self.cancel = os.path.join(folder, "run.lock"), cancel
        self.file = None

    def __enter__(self):
        self.file = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        while True:
            try:
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if self.cancel and self.cancel.is_set:
                    return self   # `run` then starts nothing
                time.sleep(0.05)

    def __exit__(self, *_):
        os.close(self.file)

    @staticmethod
    def is_busy(path):
        """Whether a run holds this lock file now."""
        try:
            file = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return False
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True
        finally:
            os.close(file)
