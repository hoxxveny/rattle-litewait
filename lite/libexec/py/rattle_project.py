"""Finds a Rattle project's files, and keeps every path inside the folders that it may be in.

Every run is of a snapshot: a private copy of the project's regular files. So nobody can change a source between two looks
of the compiler at it, and the compiler finds no symbolic link to follow. By itself it reads only what is in a crate's src/
folder: upstream refuses an `include_str!` or a `#[path]` that leaves it (compiler/driver/src/modules).
"""

import hashlib
import os
import re
import shutil
import stat
import tempfile
import threading
import time

OUT = ".rattle-litewait"
CONF = "rattle-litewait.conf"
STD = ("core", "os", "access", "heap", "global", "alloc", "std")
SOURCES = ("src", "specs", "lemmas", "proofs", "c")
MAX_FILES = 20_000
MAX_BYTES = 200_000_000    # of a project's sources
MAX_OTHERS = 50_000_000    # of its other files, which only its tests may want
NOT_COPIED = (OUT, ".git", "node_modules", "target")


class PathError(Exception):
    """A path that isn't allowed, or a folder that isn't a project. The message is for the caller."""


def is_inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def inside(roots, path, base=None):
    """The real path of `path`, which has to be in one of the roots. A symbolic link can't lead out of them."""
    if not isinstance(path, str) or "\0" in path:
        raise PathError("that isn't a path")
    real = os.path.realpath(os.path.join(base or roots[0], os.path.expanduser(path)))
    if not any(is_inside(real, root) for root in roots):
        raise PathError("%s is outside the folders that this server may use: %s" % (path, ", ".join(roots)))
    return real


def root_file(project):
    for name in ("src/main.rt", "src/lib.rt"):
        if os.path.isfile(os.path.join(project, name)):
            return name
    return None


def default_roots(project):
    """Where a project that a person runs by hand may have files: its folder, or the one that has its crates/."""
    parent = os.path.dirname(project)
    return [os.path.dirname(parent) if os.path.basename(parent) == "crates" else project]


def own_folder(project):
    """The project's .rattle-litewait folder, which has to be a real one, so that nothing is written through a link."""
    path = os.path.join(project, OUT)
    if os.path.islink(path):
        raise PathError("%s is a symbolic link, so nothing can be written there safely" % path)
    os.makedirs(path, exist_ok=True)
    return path


def write_own(project, name, data):
    """Writes a file in .rattle-litewait in one step. It replaces a link there, and never follows it."""
    folder = own_folder(project)
    handle, path = tempfile.mkstemp(prefix=".new-", dir=folder)
    with os.fdopen(handle, "wb") as file:
        file.write(data if isinstance(data, bytes) else data.encode("utf-8", "replace"))
    os.replace(path, os.path.join(folder, name))


def read_inside(path, roots, most=MAX_BYTES):
    """A regular file's bytes and mode, or None for a pipe or a device. It checks the file that it opened, not only its name."""
    handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(handle, "rb") as file:
        about = os.fstat(handle)
        if not stat.S_ISREG(about.st_mode):
            return None
        real = os.readlink("/proc/self/fd/%d" % handle)
        if not any(is_inside(real, root) for root in roots):
            raise _leaves(path)
        if about.st_size > most:
            raise PathError("%s is too large" % path)
        return file.read(most), about.st_mode & 0o777


def _leaves(path):
    return PathError("%s leads outside the folders that may be used here" % path)


def _files_below(path, roots, above=()):
    """The files in a folder, in order. It follows a link only if that stays in the roots, and never in a circle."""
    real = os.path.realpath(path)
    if not any(is_inside(real, root) for root in roots):
        raise _leaves(path)
    if real in above:
        return
    if not os.path.isdir(path):
        if os.path.lexists(path):
            yield path
        return
    for name in sorted(os.listdir(path)):
        yield from _files_below(os.path.join(path, name), roots, (*above, real))


def find_project(file):
    """The project that a file belongs to: the nearest folder above it with a src/main.rt or src/lib.rt.

    A crate in crates/ is checked as a part of the program above it, if that uses it.
    """
    folder = os.path.dirname(os.path.abspath(file))
    while True:
        if root_file(folder):
            parent = os.path.dirname(folder)
            above = os.path.dirname(parent)
            if os.path.basename(parent) == "crates" and root_file(above) and folder in local_crates(above).values():
                return above
            return folder
        if os.path.dirname(folder) == folder:
            return None
        folder = os.path.dirname(folder)


def settings(folder):
    """The lines of a rattle-litewait.conf as {key: [value]}. The command itself reports what is wrong in one."""
    found = {}
    try:
        with open(os.path.join(folder, CONF), encoding="utf-8", errors="replace") as file:
            for line in file:
                words = line.split()
                if words and not words[0].startswith("#"):
                    found.setdefault(words[0], []).extend(words[1:])
    except OSError:
        pass
    return found


def crate_name(project):
    """As `crate_name` in bin/rattle-litewait gives it."""
    named = settings(project).get("name")
    if named:
        return named[-1]
    name = re.sub(r"[^a-z0-9_]", "_", re.sub(r"[A-Z]", lambda it: it.group().lower(), os.path.basename(project)))
    return name if re.match(r"[a-z_]", name) else "app_" + name


def local_crates(project):
    """The local crates that a project uses, even indirectly, as {name: folder}. It isn't itself one of them."""
    folder = os.path.join(project, "crates")
    if not os.path.isdir(folder) and os.path.basename(os.path.dirname(project)) == "crates":
        folder = os.path.dirname(project)
    found, left = {}, list(settings(project).get("deps", []))
    while left:
        name = left.pop()
        path = os.path.join(folder, name)
        if name in STD or name in found or not re.fullmatch(r"\w+", name) or not os.path.isdir(path):
            continue
        found[name] = path
        left += settings(path).get("deps", [])
    return dict(sorted(found.items()))


def _crate_folders(project, roots):
    """The project's folder and those of its local crates, as {path from the project's own folder: folder}.

    A crate that is itself in crates/ uses the ones beside it, which then have to be in the roots too.
    """
    found = {".": project}
    crates = os.path.join(project, "crates")
    if os.path.lexists(crates):
        if not any(is_inside(os.path.realpath(crates), root) for root in roots):
            raise _leaves(crates)
        for name in sorted(os.listdir(crates)) if os.path.isdir(crates) else []:
            found["crates/" + name] = os.path.join(crates, name)
    elif os.path.basename(os.path.dirname(project)) == "crates":
        for name, folder in local_crates(project).items():
            if not any(is_inside(os.path.realpath(folder), root) for root in roots):
                raise PathError("%s uses the crate '%s' beside it, and %s is outside the folders that may be used here. Give the "
                                "folder that has crates/ instead: %s" % (project, name, folder, os.path.dirname(os.path.dirname(project))))
            found["../" + name] = folder
    return found


def source_files(project, roots):
    """Every file that the project's commands may read, as (path from the project's folder, bytes, mode), always in one order."""
    count = size = 0
    for name, folder in _crate_folders(project, roots).items():
        for part in (CONF, *SOURCES):
            for path in _files_below(os.path.join(folder, part), roots):
                try:
                    read = read_inside(path, roots)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                if read is None:
                    continue
                count, size = count + 1, size + len(read[0])
                if count > MAX_FILES or size > MAX_BYTES:
                    raise PathError("%s has too many files, or too large ones, to be one Rattle project" % project)
                yield os.path.normpath(os.path.join(name, os.path.relpath(path, folder))), *read


def _note(digest, name, data):
    name = name.encode("utf-8", "surrogateescape")
    digest.update(b"%d %s %d\n" % (len(name), name, len(data)))
    digest.update(data)


def fingerprint(project, roots=None):
    """A hash of the project's sources. It changes if any of them does."""
    digest = hashlib.sha256()
    for name, data, _ in source_files(project, roots or default_roots(project)):
        _note(digest, name, data)
    return digest.hexdigest()


def _remove(top):
    """A program that was stopped may write a last file while its folder goes, so this tries again."""
    for wait in (0, 0.05, 0.2, 0.5, 1, 2):
        time.sleep(wait)
        shutil.rmtree(top, ignore_errors=True)
        if not os.path.lexists(top):
            return


class Snapshot:
    """A private copy of a project, for one run. `folder` is the project in it, and `fingerprint` is that of the copy."""

    _all = set()
    _lock = threading.Lock()
    _closed = False

    def __init__(self, project, roots, with_others=False):
        with Snapshot._lock:
            if Snapshot._closed:
                raise PathError("this program is about to end")
            self.top = tempfile.mkdtemp(prefix="rattle-litewait-")   # only this user can open it
            Snapshot._all.add(self.top)
        self.left_out = []
        try:
            nested = os.path.basename(os.path.dirname(project)) == "crates"
            self.folder = os.path.join(self.top, *(["crates"] if nested else []), os.path.basename(project))
            os.makedirs(self.folder)
            self.temporary = os.path.join(self.top, "tmp")
            os.mkdir(self.temporary)
            digest = hashlib.sha256()
            for name, data, mode in source_files(project, roots):
                self._write(name, data, mode)
                _note(digest, name, data)
            self.fingerprint = digest.hexdigest()
            if with_others:
                self._copy_others(project, roots)
        except BaseException:
            self.remove()
            raise

    def _write(self, name, data, mode):
        if Snapshot._closed:
            raise PathError("this program is about to end")
        path = os.path.normpath(os.path.join(self.folder, name))
        if not is_inside(path, self.top):
            raise PathError("%s would be written outside the copy" % name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as file:
            file.write(data)
        os.chmod(path, mode | 0o600)

    def _copy_others(self, project, roots):
        """What a test may open by its path from the project's folder, such as data/ or python/."""
        size = 0
        for part in sorted(os.listdir(project)):
            if part in (*NOT_COPIED, *SOURCES, CONF, "crates"):
                continue
            for path in _files_below(os.path.join(project, part), roots):
                if size > MAX_OTHERS or os.path.getsize(path) > MAX_OTHERS:
                    self.left_out.append(part)
                    break
                read = read_inside(path, roots)
                if read:
                    size += len(read[0])
                    self._write(os.path.relpath(path, project), *read)

    def remove(self):
        _remove(self.top)
        Snapshot._all.discard(self.top)

    @staticmethod
    def close():
        """From now on nobody makes a copy, or goes on with one."""
        with Snapshot._lock:
            Snapshot._closed = True

    @staticmethod
    def remove_all():
        """For a server that ends at once."""
        for top in list(Snapshot._all):
            _remove(top)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.remove()
