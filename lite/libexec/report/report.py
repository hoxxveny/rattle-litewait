# SPDX-License-Identifier: Apache-2.0
"""`rattle-litewait report`: one page that says what was proved, what wasn't, and what that rests on. docs/REPORT.md"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "doubt"))

import antt_clause  # noqa: E402
import project as projects  # noqa: E402
from examples import scope_of  # noqa: E402
from page import write_page  # noqa: E402
from rattle_source import Clause, Crate, Function, SourceFile, read_crate  # noqa: E402

RECORD = Path(".rattle-litewait") / "report-run.json"
DOUBT = Path(".rattle-litewait") / "doubt.json"
GOOD = ("VERIFIED", "PROVED", "PARTLY PROVED")
MAX_MESSAGE = 400                       # lines of the compiler's message to show


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# ---- The run ---------------------------------------------------------------------------------------------------------

def run_verify(folder: Path, cli: str, bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Runs `rattle-litewait verify`, and says how it went. Only its exit code and its own last words decide."""
    before = projects.hashes(folder)
    record = folder / RECORD
    if record.exists():
        record.unlink()
    say("Running `rattle-litewait verify` now.")
    started = now()
    ran = subprocess.run([cli, "verify"], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         errors="replace", env=dict(os.environ, NO_COLOR="1"))
    after = projects.hashes(folder)
    said = re.search(r"^(VERIFIED|PROVED|PARTLY PROVED)\b", ran.stdout, re.M)
    crate = re.search(r"^verifying (\S+?)\. ", ran.stderr, re.M)
    result: Dict[str, Any] = {
        "date": started, "sources": before, "sources_sha256": projects.combined(before), "exit_code": ran.returncode,
        "crate": crate.group(1) if crate else "", "compiler_sha256": bundle["compiler_sha256"],
        "manifest_sha256": bundle.get("manifest_sha256"),
        "crates_below": [c for c in dict.fromkeys(re.findall(r"^  theorem (\S+)$", ran.stderr, re.M))]}
    if ran.returncode == 0 and said:
        result["status"], result["said"] = said.group(1), ran.stdout.strip()
        result["axioms"] = _axioms(ran.stdout)
        if before != after:
            result["status"], result["changed"] = "STALE", _changes(before, after)
        else:
            record.parent.mkdir(exist_ok=True)
            record.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    else:
        lines = ran.stderr.strip().split("\n")
        result.update(status="NOT VERIFIED", why="`rattle-litewait verify` failed.", goals=_goals(ran.stderr),
                      message="\n".join(lines[:MAX_MESSAGE]), message_cut=max(0, len(lines) - MAX_MESSAGE))
    return result


def recorded_run(folder: Path, bundle: Dict[str, Any]) -> Dict[str, Any]:
    """The last run that passed, if everything that it read is still the same."""
    current = projects.hashes(folder)
    try:
        result = json.loads((folder / RECORD).read_text())
        if result["status"] not in GOOD or not isinstance(result["sources"], dict):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "NOT VERIFIED", "why": "There is no record here of a run that passed.", "goals": [], "message": "",
                "message_cut": 0, "date": now(), "sources": current, "sources_sha256": projects.combined(current), "crate": "",
                "crates_below": []}
    result["is_recorded"] = True
    changed = _changes(result["sources"], current)
    for key, name in (("compiler_sha256", "the compiler"), ("manifest_sha256", "the bundle's manifest")):
        if result.get(key) != bundle.get(key):
            changed.append(f"{name} (another one)")
    if changed:
        result.update(status="STALE", changed=changed, sources=current, sources_sha256=projects.combined(current))
    return result


def _changes(old: Dict[str, str], new: Dict[str, str]) -> List[str]:
    return [f"{n} ({'removed' if n not in new else 'added' if n not in old else 'changed'})"
            for n in sorted(set(old) | set(new)) if old.get(n) != new.get(n)]


def _axioms(out: str) -> List[str]:
    if re.search(r"^Axioms: none$", out, re.M):
        return []
    given = re.search(r"^It holds only if these axioms do: (.*)$", out, re.M)
    if given:
        return given.group(1).split()
    listed = re.search(r"^Axioms \(.*\):\n((?:  .*\n?)+)", out, re.M)
    if listed:
        return [line[2:] for line in listed.group(1).rstrip("\n").split("\n")]
    return ["This report couldn't read the list that `verify` printed. Read it there."]


def _goals(message: str) -> List[Dict[str, str]]:
    """Each goal that Rattle left open, with its function."""
    found, function = [], ""
    for line in message.split("\n"):
        named = re.match(r"error: `(.*?)` has goals", line)
        function = named.group(1) if named else function
        goal = re.match(r"    goal (\S+?),?(?: line (\d+))? : (.*)", line)
        if goal:
            found.append({"function": function, "goal": goal.group(1), "line": goal.group(2) or "", "claim": goal.group(3)})
    return found


# ---- What the sources say --------------------------------------------------------------------------------------------

def read_conf(folder: Path) -> Dict[str, List[str]]:
    """The axioms, unproved modules and dependencies in rattle-litewait.conf. The CLI has checked the file by now."""
    found: Dict[str, List[str]] = {"axiom": [], "unproved": [], "deps": []}
    path = folder / projects.CONF
    for line in path.read_text(errors="replace").split("\n") if path.is_file() else []:
        words = line.split()
        if words and words[0] in found:
            found[words[0]] += words[1:]
    return found


def reading(text: str, scope: antt_clause.Scope) -> Dict[str, Any]:
    try:
        return {"english": antt_clause.english(text, scope)}
    except (antt_clause.NotCovered, RecursionError) as why:
        return {"english": None, "why": str(why) if isinstance(why, antt_clause.NotCovered) else "it is nested too deeply"}


CLAUSES = {
    "requires": "Callers have to make sure of this", "ensures": "When it returns, this holds",
    "total_if": "It ends if this holds", "panics_only_if": "If it panics, this holds",
    "always": "This holds after each system call that it makes", "canceled": "This holds if its future is dropped early",
    "ghost": "A value that only the contract sees", "spec": "A whole specification of its run", "for": "A clause of another kind"}


def clause_facts(clause: Clause, scope: antt_clause.Scope) -> Dict[str, Any]:
    fact: Dict[str, Any] = {"clause": clause.title, "text": _dedent(clause.text), "line": clause.line,
                            "means": CLAUSES.get(clause.word, "A clause of another kind")}
    if clause.word in ("requires", "ensures") and not clause.starred and clause.name != "io":
        fact.update(reading(clause.text, scope))
        if clause.name:
            fact["means"] += f" (`{clause.name}`)"
    elif clause.word in ("total_if", "panics_only_if"):
        fact.update(reading(clause.text, scope))
    else:
        fact.update(english=None, why="it is a kind of clause that these rules don't read")
    fact["names"] = antt_clause.quoted_names(clause.text, scope)
    return fact


def _dedent(text: str) -> str:
    lines = text.strip("\n").rstrip().split("\n")
    rest = [len(line) - len(line.lstrip()) for line in lines[1:] if line.strip()]
    cut = min(rest) if rest else 0
    return "\n".join([lines[0].strip()] + [line[cut:] for line in lines[1:]]).strip()


def function_facts(f: Function, source: SourceFile, crate: Crate, unproved: List[str]) -> Dict[str, Any]:
    scope = scope_of(f, source.ghost_imports)
    is_dialect = crate.is_rust_dialect(f.module)
    fact: Dict[str, Any] = {
        "name": f.path, "file": f.file, "line": f.line, "signature": _dedent(f"{f.visibility} {f.signature}"), "comment": f.comment,
        "public": f.is_pub, "clauses": [clause_facts(c, scope) for c in f.clauses], "promises": [], "not_claimed": [],
        "marks": [a for a in f.attributes if re.fullmatch(r"total|never_panics|partial|unconfined", a)],
        "rust_dialect": is_dialect}
    left_out = next((m for m in unproved if f.module[:len(m.split("-"))] == tuple(m.split("-"))), None)
    if left_out:
        fact["unproved_module"] = left_out
    words = {c.word for c in f.clauses}
    says, lacks = fact["promises"], fact["not_claimed"]

    if f.owner_kind == "trait impl":
        lacks.append("This method's contract is written on its trait, and not here.")
    if "spec" in words:
        lacks.append("It has a `spec`, which can replace or limit what its marks say of ending, panics and IO. This report doesn't read those.")
        return fact
    is_total = f.has("total") or (crate.crate_mark("total") and not f.has("partial"))
    never = is_total or f.has("never_panics") or crate.crate_mark("never_panics")
    if "total_if" in words:
        lacks.append("It may run forever where its `total_if` doesn't hold.")
    elif is_total:
        says.append("It ends, if no thread is starved.")
    else:
        lacks.append("It may run forever. What it promises holds only if it returns.")
    if "panics_only_if" in words:
        says.append("It panics only as its `panics_only_if` says.")
    elif never:
        says.append("It never panics.")
    elif is_dialect:
        lacks.append("It may panic, which stops the program. It is in the Rust dialect, where an overflow or a bad index panics.")
    else:
        lacks.append("It may panic, which stops the program, for example at an `assert!`.")
    if f.generics and (is_total or never):
        lacks.append("It is generic, so those two marks hold only as far as the methods of the types that it is given keep them too.")
    if not f.promises:
        lacks.insert(0, "It has no `ensures`, so nothing is claimed about its result or what it changes.")
    if "requires" in words:
        lacks.append("Nothing checks its `requires` at run time. If a caller that no proof covers breaks it, none of this holds, not even safety.")
    main = next((m for m in crate.functions if m.path == "main"), None)
    is_open = crate.is_rust_dialect(()) and not (main and main.clauses) and not any(c.name == "io" for c in f.clauses)
    if f.has("unconfined") or is_open:
        lacks.append("It may do any IO, such as printing or reading, and it may exit the program.")
    return fact


def type_facts(crate: Crate) -> List[Dict[str, Any]]:
    found = []
    for source in crate.files:
        for name, is_pub, clause in source.invariants:
            scope = antt_clause.Scope({}, source.ghost_imports)
            found.append({"type": "::".join(source.module + (name,)), "public": is_pub, "file": source.path, "name": clause.name,
                          "text": _dedent(clause.text), "line": clause.line, **reading(clause.text, scope)})
    return found


def definition_files(folder: Path) -> List[Dict[str, str]]:
    found = []
    for part in ("specs", "lemmas"):
        for path in sorted((folder / part).rglob("*.antt")) if (folder / part).is_dir() else []:
            found.append({"file": str(path.relative_to(folder)), "text": path.read_text(errors="replace")})
    return found


def doubt_facts(folder: Path, sources_sha256: str, compiler: str) -> Dict[str, Any]:
    path = folder / DOUBT
    if not path.is_file():
        return {"state": "none"}
    try:
        read = json.loads(path.read_text())
        if read["sources_sha256"] != sources_sha256 or read["compiler_sha256"] != compiler:
            return {"state": "old", "date": str(read.get("date", ""))}
        for e in read["functions"]:                                      # what the page needs has to be there
            _ = e["name"], e["file"], e["line"], e["score"], [(m["verdict"], m["says"]) for m in e["mutants"]]
        return {"state": "current", "results": read}
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "unreadable"}


def gather(folder: Path, cli: str, home: Path, use_record: bool) -> Dict[str, Any]:
    root = projects.root_of(folder)
    if not (home / "bin" / "rattle").is_file():
        raise projects.ProjectError(f"there is no compiler at {home / 'bin' / 'rattle'}. Set RATTLE_LITEWAIT_HOME, or install a bundle")
    bundle = projects.bundle_facts(home)
    run = recorded_run(folder, bundle) if use_record else run_verify(folder, cli, bundle)
    crate = read_crate(folder, root)
    conf = read_conf(folder)
    below = [c for c in run.get("crates_below", []) if c != run.get("crate")]
    unproved = {"this crate": conf["unproved"]} if conf["unproved"] else {}
    for name in below:
        other = read_conf(projects.crates_folder(folder) / name)
        if other["unproved"]:
            unproved[name] = other["unproved"]
    functions = [function_facts(f, crate.file_of(f), crate, conf["unproved"]) for f in crate.functions if not f.is_test]
    shown = [f for f in functions if f["public"] or f["name"] == "main"]
    macros = [m for s in crate.files for m in s.macros]
    unread = list(crate.problems)
    if macros:
        unread.append("Macros can write items, and this report doesn't see those. They are here: " + ", ".join(macros))
    version = subprocess.run([cli, "--version"], capture_output=True, text=True).stdout.split("\n")[0]
    name = run.get("crate") or folder.resolve().name
    return {
        "format": 1, "command": "report", "status": run["status"], "is_program": root.endswith("main.rt"), "crate": name,
        "date": now(), "run": run, "version": version, "bundle": bundle, "functions": shown,
        "internal": [f for f in functions if f not in shown and f["clauses"]],
        "silent": sum(1 for f in functions if f not in shown and not f["clauses"]),
        "types": type_facts(crate), "definitions": definition_files(folder),
        "tests": [f.path for f in crate.functions if any(a == "test" for a in f.attributes)],
        "axioms": run.get("axioms"), "conf_axioms": conf["axiom"], "unproved": unproved, "crates_below": below,
        "foreign": [x for s in crate.files for x in s.foreign] + (["the C code in c/"] if (folder / "c").is_dir() else []),
        "unread": unread, "doubt": doubt_facts(folder, run["sources_sha256"], str(bundle["compiler_sha256"]))}


def main(words: List[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="rattle-litewait report", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Writes a page for a reader who doesn't know Rattle: what each public function promises, what isn't promised,\n"
                    "and what the proofs rest on. It runs `rattle-litewait verify` first, and says how that went.",
        epilog="The page is one HTML file with no scripts, which needs no network. If verify fails, the page still gets written, and\n"
               "says NOT VERIFIED. It has the results of `rattle-litewait doubt` too, if those are about the same sources.\n"
               "The exit code is 0 if the proofs hold, and 1 if they don't, if the record is out of date, or if there is none.")
    parser.add_argument("--out", metavar="FILE.html", help="where to write the page (default: .rattle-litewait/report.html)")
    parser.add_argument("--json", action="store_true", help="also print what the page says, as JSON")
    parser.add_argument("--recorded", action="store_true",
                        help="don't run verify; use the last run of `report` that passed, if nothing has changed since")
    options = parser.parse_args(words)
    cli, home = os.environ.get("RATTLE_LITEWAIT"), os.environ.get("RATTLE_LITEWAIT_HOME")
    if not cli or not home:
        say("report: run this as `rattle-litewait report`")
        return 2
    folder = Path.cwd()
    out = Path(options.out) if options.out else folder / ".rattle-litewait" / "report.html"
    if out.suffix.lower() not in (".html", ".htm"):
        parser.error("--out needs a name that ends in .html")
    try:
        facts = gather(folder, cli, Path(home), options.recorded)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(write_page(facts), encoding="utf-8")
    except (projects.ProjectError, OSError) as error:
        say(f"rattle-litewait: {error}")
        return 1
    except KeyboardInterrupt:
        say("Stopped, and wrote no report.")
        return 130
    if options.json:
        print(json.dumps(facts, indent=1, ensure_ascii=False))
    say(f"{facts['status']}. Wrote {out}")
    return 0 if facts["status"] in GOOD else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
