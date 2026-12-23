"""Project templates, copied unchanged from upstream by scripts/import_upstream.py.

A new empty project starts from an upstream example too, so Studio never ships invented starter code:
a binary starts from upstream's `hello`, a library from the guide's `max` example.
"""

import json
from functools import lru_cache
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
DEFAULT_FOR_KIND = {"binary": "hello", "library": "contracts-max"}


@lru_cache
def manifest() -> list[dict]:
    path = TEMPLATE_DIR / "manifest.json"
    if not path.exists():
        return []
    return json.loads(path.read_text())


def get(template_id: str) -> dict | None:
    return next((t for t in manifest() if t["id"] == template_id), None)


def files_of(template_id: str) -> dict[str, str]:
    template = get(template_id)
    if template is None:
        raise KeyError(template_id)
    root = TEMPLATE_DIR / template_id
    return {name: (root / name).read_text() for name in template["files"]}


def public_list() -> list[dict]:
    return [{key: t[key] for key in ("id", "title", "description", "category", "kind", "status",
                                       "upstream_path", "upstream_commit")} for t in manifest()]
