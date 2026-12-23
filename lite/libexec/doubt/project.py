# SPDX-License-Identifier: Apache-2.0
"""What `doubt` and `report` both need to know of a project: its files, their hashes, and the bundle."""
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Dict, List

PARTS = ("src", "specs", "lemmas", "proofs", "c")
CONF = "rattle-litewait.conf"


class ProjectError(Exception):
    pass


def root_of(folder: Path) -> str:
    for root in ("src/main.rt", "src/lib.rt"):
        if (folder / root).is_file():
            return root
    raise ProjectError("no src/main.rt or src/lib.rt here. Run this inside a project folder")


def need_bundle(home: Path) -> None:
    for part in ("bin/rattle", "lib", "proofs"):
        if not (home / part).exists():
            raise ProjectError(f"this needs a bundle with proofs, and {home / part} is missing. Set RATTLE_LITEWAIT_HOME, or install one")


def crates_folder(folder: Path) -> Path:
    """Where the local crates lie: in crates/, or beside this one if it is such a crate itself (as the CLI has it)."""
    if not (folder / "crates").is_dir() and folder.resolve().parent.name == "crates":
        return folder.resolve().parent
    return folder / "crates"


def _own_files(folder: Path) -> List[Path]:
    found = [folder / CONF] if (folder / CONF).is_file() else []
    for part in PARTS:
        for base, folders, names in os.walk(folder / part, followlinks=True):
            folders.sort()
            found += [Path(base) / n for n in names]
    return found


def hashes(folder: Path) -> Dict[str, str]:
    """The SHA-256 of each file that a proof of this project can read, but for the bundle's."""
    files = {str(p.relative_to(folder)): p for p in _own_files(folder)}
    crates = crates_folder(folder)
    if crates.is_dir():
        for crate in sorted(crates.iterdir()):
            if (crate / "src").is_dir() and crate.resolve() != folder.resolve():
                files.update({f"crates/{crate.name}/{p.relative_to(crate)}": p for p in _own_files(crate)})
    return {name: hashlib.sha256(files[name].read_bytes()).hexdigest() for name in sorted(files)}


def combined(files: Dict[str, str]) -> str:
    """One hash for all of them. It is that of a `sha256sum` list, sorted by name."""
    return hashlib.sha256("".join(f"{h}  {n}\n" for n, h in sorted(files.items())).encode()).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as opened:
        for block in iter(lambda: opened.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def bundle_facts(home: Path) -> Dict[str, object]:
    facts: Dict[str, object] = {"compiler": str(home / "bin" / "rattle"), "compiler_sha256": file_hash(home / "bin" / "rattle")}
    manifest = home / "manifest.json"
    if manifest.is_file():
        facts["manifest_sha256"] = file_hash(manifest)
        try:
            read = json.loads(manifest.read_text())
        except ValueError:
            read = {}
        for key in ("name", "upstream_commit"):
            facts[key] = read.get(key)
        facts["manifest_compiler_sha256"] = read.get("rattle_sha256")
    hashes_file = home / "proofs" / "logic.hashes"
    if hashes_file.is_file():
        facts["logic_hashes_sha256"] = file_hash(hashes_file)
    return facts


def copy_project(folder: Path, into: Path) -> Path:
    """Copies the project's sources, and gives the copy's folder. It keeps the folder's name, which can be the crate's."""
    skip = shutil.ignore_patterns(".rattle-litewait", ".git", "node_modules", "target")
    folder = folder.resolve()
    if folder.parent.name == "crates" and not (folder / "crates").is_dir():
        shutil.copytree(folder.parent, into / "crates", ignore=skip)
        return into / "crates" / folder.name
    copy = into / folder.name
    copy.mkdir()
    for part in PARTS + ("crates",):
        if (folder / part).is_dir():
            shutil.copytree(folder / part, copy / part, ignore=skip)
    if (folder / CONF).is_file():
        shutil.copy(folder / CONF, copy / CONF)
    return copy
