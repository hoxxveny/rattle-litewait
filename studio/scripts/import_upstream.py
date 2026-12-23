#!/usr/bin/env python3
"""Copies project templates and docs from a local clone of anthropics/rattle at the pinned commit.

    python3 scripts/import_upstream.py /path/to/anthropics/rattle

Templates go to backend/studio/templates/, docs to web/content/upstream/. Every copied file keeps its upstream
license header, and a NOTICE file records where it came from. Templates start with status "untested": run
`studio smoke-test-templates` on a real worker to mark which ones build with the installed toolchain.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

PINNED = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "backend" / "studio" / "templates"
DOCS = ROOT / "web" / "content" / "upstream"

FIRST_PROGRAMS_PANIC = {"bowling_night", "dungeon_crawl", "grocery_receipt", "matrix_product", "meter_ring_buffer",
                        "weekly_timesheet"}

# (template id, upstream folder, kind, deps, title, description, expected-output file)
CURATED = [
    ("hello", "rattle/tests/programs/hello", "binary", ["std"], "Hello",
     "Prints hello. The smallest complete program, in the Rust dialect.", "output"),
    ("contracts-max", "rattle/tests/programs/separate/a", "library", ["std"], "Contracts: max",
     "A library crate with contracts: the guide's max with an ensures clause, plus a trait with ghost members. "
     "Specs in specs/, proofs in proofs/.", None),
    ("io-cat", "rattle/tests/programs/cat", "binary", ["std"], "Proved IO: cat",
     "Copies standard input to standard output, with a contract about its system calls.", None),
    ("save", "rattle/tests/programs/save", "binary", ["std"], "Proved IO: save",
     "A program with specs, invariants and a guarantee about what it writes.", None),
]

DOC_FILES = [
    ("guide", "rattle/docs/GUIDE.md", "A guide to Rattle"),
    ("reference", "rattle/docs/REFERENCE.md", "Reference"),
    ("by-hand", "rattle/docs/BY_HAND.md", "Handwritten proofs"),
    ("macros", "rattle/docs/MACROS.md", "Macros"),
    ("threat-model", "rattle/docs/THREAT_MODEL.md", "Threat model"),
    ("antt-primer", "antt/docs/primer.md", "AnTT primer"),
    ("errors", "skills/rattle/references/errors.md", "Messages and open goals"),
    ("first-programs", "rattle/tests/first_programs/README.md", "About the first programs"),
]

COPIED_DIRS = ("src", "specs", "proofs", "lemmas")


def copy_crate(source: Path, dest: Path) -> list[str]:
    files = []
    for folder in COPIED_DIRS:
        if not (source / folder).is_dir():
            continue
        for path in sorted((source / folder).rglob("*")):
            if path.is_file() and path.suffix in (".rt", ".rs", ".antt", ".md"):
                relative = path.relative_to(source)
                (dest / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest / relative)
                files.append(str(relative))
    return files


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    repo = Path(sys.argv[1]).resolve()
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()
    if head != PINNED:
        sys.exit(f"{repo} is at {head}, not the pinned commit {PINNED}")

    if TEMPLATES.exists():
        shutil.rmtree(TEMPLATES)
    TEMPLATES.mkdir(parents=True)
    manifest = []

    def add(template_id, folder, kind, deps, title, description, expected, category):
        source = repo / folder
        dest = TEMPLATES / template_id
        files = copy_crate(source, dest)
        if expected and (source / expected).is_file():
            shutil.copyfile(source / expected, dest / "expected-output.txt")
            files.append("expected-output.txt")
        manifest.append({
            "id": template_id, "title": title, "description": description, "category": category,
            "kind": kind, "settings": {"deps": deps, "o3": False, "const_eval": False, "axioms": []},
            "upstream_path": folder, "upstream_commit": PINNED, "files": files,
            # Set by `studio smoke-test-templates` after a real worker builds it.
            "status": "untested",
        })

    for template in CURATED:
        add(*template, category="Contracts and proofs" if template[0] != "hello" else "Start here")

    first = repo / "rattle/tests/first_programs"
    for program in sorted(p.name for p in first.iterdir() if p.is_dir()):
        title = program.replace("_", " ").capitalize()
        note = " It ends in a panic on purpose (upstream's note)." if program in FIRST_PROGRAMS_PANIC else ""
        add(f"first-{program.replace('_', '-')}", f"rattle/tests/first_programs/{program}", "binary", ["std"],
            title, "An ordinary program in the Rust dialect. Verified safe with no contracts." + note,
            "expected.txt", "First programs")

    (TEMPLATES / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (TEMPLATES / "NOTICE").write_text(
        "These templates are copied unchanged from https://github.com/anthropics/rattle at commit\n"
        f"{PINNED}.\nCopyright 2026 Anthropic PBC. Licensed under the Apache License 2.0.\n"
        "Each source file keeps its upstream license header.\n")

    if DOCS.exists():
        shutil.rmtree(DOCS)
    DOCS.mkdir(parents=True)
    index = []
    for slug, path, title in DOC_FILES:
        shutil.copyfile(repo / path, DOCS / f"{slug}.md")
        index.append({"slug": slug, "title": title, "upstream_path": path})
    (DOCS / "index.json").write_text(json.dumps({"commit": PINNED, "docs": index}, indent=2) + "\n")
    shutil.copyfile(repo / "LICENSE", DOCS / "LICENSE")

    print(f"Copied {len(manifest)} templates and {len(index)} docs from {PINNED[:12]}.")


if __name__ == "__main__":
    main()
