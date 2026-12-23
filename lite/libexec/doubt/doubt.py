# SPDX-License-Identifier: Apache-2.0
"""`rattle-litewait doubt`: which small changes to the code would its proof not notice?  docs/DOUBT.md explains it."""
import argparse
import datetime
import json
import os
import signal
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import project as projects
from examples import CantTry, Examples
from mutate import Mutant, mutants_of
from prove import Prover, Trial, mir_names, names_for_only
from rattle_source import Crate, Function, SourceError, read_crate

RESULTS = Path(".rattle-litewait") / "doubt.json"
SCORE_MEANS = ("the changes that the proof rejects, out of those that it rejects and those that slip through. Changes that "
               "gave the same result as the original on every input tried, and those that this couldn't decide, are left out. It can "
               "be too high, since a rejection may only mean that the tactic gave up, and 100% isn't proof of a complete contract. "
               "It can be too low where no input could be tried, since a change that makes no difference then counts too")
ORDER = {"body": 0, "comparison": 1, "condition": 2, "statement": 3, "constant": 4, "arguments": 5, "operator": 6}
# How each changed version ended up.
SURVIVED, SAME, CAUGHT, CAUGHT_SAME, UNDECIDED = "survived", "survived, no difference seen", "rejected", \
    "rejected, no difference seen", "undecided"


def say(text: str = "") -> None:
    print(text, file=sys.stderr, flush=True)


class Doubt:
    def __init__(self, folder: Path, options, cli: str, home: Path):
        self.folder, self.options, self.cli, self.home = folder, options, cli, home
        self.root = projects.root_of(folder)
        projects.need_bundle(home)
        self.hashes = projects.hashes(folder)
        self.started = time.monotonic()
        self.result: Dict[str, Any] = {
            "format": 1, "command": "doubt", "complete": False, "score_means": SCORE_MEANS,
            "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "sources": self.hashes, "sources_sha256": projects.combined(self.hashes),
            "compiler_sha256": projects.file_hash(home / "bin" / "rattle"), "functions": [], "notes": [],
            "only": options.function}

    def note(self, text: str) -> None:
        self.result["notes"].append(text)
        say(f"note: {text}")

    def go(self, scratch: Path) -> None:
        copy = projects.copy_project(self.folder, scratch / "copy")
        crate = read_crate(copy, self.root)
        for problem in crate.problems:
            self.note(problem)
        self.prover = Prover(copy, scratch, self.cli, self.home)
        say("Proving the unchanged code first, with `rattle-litewait verify` on a copy.")
        ran = self.prover.verify(self.options.timeout * 20)
        if ran.code != 0:
            sys.stderr.write(ran.err)
            raise projects.ProjectError("this project doesn't verify as it is, so there is no proof to doubt yet")
        self.result["crate"], self.result["verify_seconds"] = self.prover.crate, round(ran.seconds, 1)
        self.prover.timeout = float(self.options.timeout)
        ok, self.mir, error = self.prover.check()
        if not ok:
            raise projects.ProjectError(f"`rattle-litewait check` fails on the unchanged copy: {error}")
        self.prover.check_trials(str(self.root))
        self.names = mir_names(self.mir, self.prover.crate)
        self.crate, self.copy, self.scratch = crate, copy, scratch
        self.signatures: Dict[str, Function] = {}
        doubled = set()
        for f in crate.functions:
            if f.name in self.signatures:
                doubled.add(f.name)
            self.signatures[f.name] = f
        for name in doubled:                                    # two functions share it, so a call's types aren't sure
            del self.signatures[name]
        self._run(self._plan())
        self.result["complete"] = True

    def _plan(self) -> List[Dict[str, Any]]:
        """Each function's entry, with the changes to try in `todo`."""
        entries = []
        enums = {name: variants for s in self.crate.files for name, variants in s.unit_enums.items()}
        wanted = self.options.function
        chosen = [f for f in self.crate.functions if not f.is_test and f.body and f.owner_kind != "extern"
                  and (not wanted or wanted in (f.name, f.path, f.path.replace("::", "-")))]
        if wanted and not chosen:
            known = ", ".join(sorted({f.path for f in self.crate.functions if f.body and not f.is_test}))
            raise projects.ProjectError(f"no function here is called '{wanted}'. There are: {known}")
        for f in chosen:
            entry: Dict[str, Any] = {
                "name": f.path, "file": f.file, "line": f.line, "public": f.is_pub, "score": None, "mutants": [],
                "contract": [{"clause": c.title, "text": c.text.strip()} for c in f.clauses], "made": 0, "not_tried": 0,
                "doesnt_compile": 0, "same_program": 0, "seconds": 0.0}
            self.result["functions"].append(entry)
            if not f.promises:
                entry["reason"] = self._claims_nothing(f)
                continue
            source = self.crate.file_of(f)
            entry["todo"] = [(f, source, m) for m in mutants_of(source, f, self.signatures, enums)]
            entry["made"] = len(entry["todo"])
            if not entry["todo"]:
                entry["reason"] = "There is nothing in its body that these rules can change."
                continue
            entries.append(entry)
        return entries

    def _claims_nothing(self, f: Function) -> str:
        if f.owner_kind == "trait impl":
            return "Its contract is its trait's, and this doesn't try those yet."
        said = ["It has no `ensures`, so nothing is claimed but safety"]
        if f.has("total"):
            said = ["It has no `ensures`, so it claims only safety, that it doesn't panic, and that it ends"]
        elif f.has("never_panics"):
            said = ["It has no `ensures`, so it claims only safety, and that it doesn't panic"]
        elif self.crate.crate_mark("total") or self.crate.crate_mark("never_panics"):
            said = ["It has no `ensures`, so it claims only safety and what the crate's own mark says"]
        return said[0] + ". Any change of its result would go unnoticed."

    def _run(self, entries: List[Dict[str, Any]]) -> None:
        for entry in entries:                                   # the kinds that tell most come first, one of each in turn
            by_kind: Dict[str, List[Any]] = {}
            for one in entry["todo"]:
                by_kind.setdefault(one[2].kind, []).append(one)
            turns = [(place, ORDER[kind], one) for kind, ones in by_kind.items() for place, one in enumerate(ones)]
            entry["todo"] = [one for _, _, one in sorted(turns, key=lambda t: t[:2])]
        total = sum(len(e["todo"]) for e in entries)
        left = self.options.max
        shares: Dict[int, int] = {id(e): 0 for e in entries}
        while left > 0 and any(shares[id(e)] < len(e["todo"]) for e in entries):       # a fair share for each function
            for e in entries:
                if left > 0 and shares[id(e)] < len(e["todo"]):
                    shares[id(e)] += 1
                    left -= 1
        say(f"{total} small changes to try in {len(entries)} function{'s' if len(entries) != 1 else ''}."
            + (f" This run stops after {self.options.max} (--max)." if total > self.options.max else ""))
        for entry in entries:
            todo = entry.pop("todo")
            entry["not_tried"] = len(todo)
            self._function(entry, todo, shares[id(entry)])

    def _function(self, entry: Dict[str, Any], todo: List[Any], share: int) -> None:
        f, source, _ = todo[0]
        started = time.monotonic()
        entry["only"] = names_for_only(self.names, f.module, f.name, bool(f.owner_kind))
        base = self.prover.trial(entry["only"])
        if base.verdict != "proved" and entry["only"]:
            entry["only"] = []
            base = self.prover.trial([])
        if base.verdict != "proved":
            entry["reason"] = f"The trial step doesn't prove the unchanged function ({base.detail or base.verdict}), so this can't test it."
            return
        try:
            examples: Optional[Examples] = Examples(self.copy, self.scratch, self.cli, self.home, self.prover.crate, self.crate, f)
            entry["inputs_tried"] = examples.count
        except CantTry as why:
            examples, entry["no_inputs"] = None, str(why)
        say(f"\n{entry['name']}  ({entry['file']}:{entry['line']})")
        seen = {self.mir: "the original"}
        for _, _, mutant in todo[:share]:
            one = self._mutant(entry, f, source, mutant, examples, seen)
            entry["not_tried"] -= 1
            if one:
                entry["mutants"].append(one)
                self._tell(one)
            _tally(entry)
            entry["seconds"] = round(time.monotonic() - started, 1)

    def _mutant(self, entry, f: Function, source, mutant: Mutant, examples: Optional[Examples], seen) -> Optional[Dict[str, Any]]:
        started = time.monotonic()
        changed = mutant.apply(source.text)
        try:
            self.prover.write(source.path, changed)
            ok, mir, _ = self.prover.check()
            if not ok:
                entry["doesnt_compile"] += 1
                return None
            if mir in seen:                                     # the compiler makes the same program of both
                entry["same_program"] += 1
                return None
            seen[mir] = mutant.says
            one: Dict[str, Any] = {"line": mutant.line, "column": mutant.start - source.text.rfind("\n", 0, mutant.start),
                                   "kind": mutant.kind, "old": mutant.old_text, "new": mutant.new_text, "goals": [],
                                   "edit": {"offset": mutant.start, "length": mutant.end - mutant.start, "text": mutant.new},
                                   "says": mutant.says.replace("{line}", str(mutant.line))}
            trial = self.prover.trial(entry["only"])
            if trial.verdict == "unfit" and self.prover.drop_answers(self._answer_names(entry, f)):
                # The hand-written proof names a loop or a step that this change removed. Try without that function's.
                again = self.prover.trial(entry["only"])
                if again.verdict == "proved" or again.verdict == "open" and not again.lacks_invariant:
                    trial, one["without_own_answers"] = again, True
            if trial.verdict == "proved" and entry["only"]:     # and does the rest of the crate still pass with it?
                whole = self.prover.trial([])
                if whole.verdict != "proved":
                    trial = Trial("failed", whole.goals, "it passes by itself, but the rest of the crate then doesn't")
            one["goals"] = trial.goals
            self._judge(one, trial, examples, changed)
            one["seconds"] = round(time.monotonic() - started, 2)
            return one
        finally:
            self.prover.restore()

    def _answer_names(self, entry, f: Function) -> List[str]:
        return entry["only"] or ["-".join(f.module + (f.name,))]

    def _judge(self, one: Dict[str, Any], trial: Trial, examples: Optional[Examples], changed: str) -> None:
        found, compared = None, False
        if examples and trial.verdict in ("proved", "open"):
            try:
                found, compared = examples.compare(changed), True
            except CantTry as why:
                one["no_example"] = str(why)
        if found:
            one["example"] = found
        if trial.verdict == "proved":
            one["verdict"] = SURVIVED if found or not compared else SAME
        elif trial.verdict == "open":
            one["verdict"] = CAUGHT if found or not compared else CAUGHT_SAME
            one["shown"] = bool(found and (found["breaks_contract"] or found["changed"] == "has undefined behaviour"))
            one["by"] = "safety" if trial.goals and not any(_is_of_contract(g) for g in trial.goals) else "contract"
        else:
            one["verdict"] = UNDECIDED
            one["detail"] = {"time": f"the proof took over {self.prover.timeout:.0f} seconds",
                             "unfit": f"a hand-written proof no longer fits the changed code: {trial.detail}"
                             }.get(trial.verdict, trial.detail)

    def _tell(self, one: Dict[str, Any]) -> None:
        short = {SURVIVED: "SURVIVES", SAME: "survives, but no difference seen", CAUGHT: "rejected",
                 CAUGHT_SAME: "rejected, but no difference seen", UNDECIDED: "undecided"}[one["verdict"]]
        say(f"  {short}: {one['says']}")


def _is_of_contract(goal: str) -> bool:
    """Whether a goal is about what the function promises, or an invariant that serves that, and not about safety alone."""
    return goal.startswith(("returns", "loop-", "prove", "canceled")) or "-preserved" in goal or "-init" in goal


def _tally(entry: Dict[str, Any]) -> None:
    count = lambda verdict: sum(m["verdict"] == verdict for m in entry["mutants"])
    entry["counts"] = {"rejected": count(CAUGHT), "survived": count(SURVIVED), "rejected_no_difference": count(CAUGHT_SAME),
                       "survived_no_difference": count(SAME), "undecided": count(UNDECIDED),
                       "rejected_and_shown_wrong": sum(m["verdict"] == CAUGHT and m.get("shown", False) for m in entry["mutants"]),
                       "rejected_by_safety_alone": sum(m["verdict"] == CAUGHT and m.get("by") == "safety" for m in entry["mutants"])}
    decided = entry["counts"]["rejected"] + entry["counts"]["survived"]
    entry["score"] = round(100 * entry["counts"]["rejected"] / decided) if decided else None


def _inputs(entry: Dict[str, Any]) -> str:
    count = entry.get("inputs_tried", 0)
    return "the only input that was tried" if count == 1 else f"all {count} inputs that were tried"


def write_text(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    add = lines.append
    if not result["complete"]:
        add("PARTIAL RESULTS: this run was stopped before its end.")
    unclaimed = [e for e in result["functions"] if "counts" not in e]
    for e in result["functions"]:
        if "counts" not in e:
            continue
        c = e["counts"]
        add("")
        add(f"{e['name']}  ({e['file']}:{e['line']})   " + (
            f"score {e['score']}%: {c['rejected']} of {c['rejected'] + c['survived']} changes rejected" if e["score"] is not None
            else "no score: no change was decided"))
        for clause in e["contract"]:
            add(f"    {clause['clause']} {{ {' '.join(clause['text'].split())} }}")
        for m in e["mutants"]:
            if m["verdict"] != SURVIVED:
                continue
            if m.get("without_own_answers"):
                add(f"  * Your contract would still hold if {m['says']}.")
                add("    (Rattle proves that version once your loop invariants and answers for it, which no longer apply, are out.)")
            else:
                add(f"  * Your proof would still pass if {m['says']}.")
            if "example" in m:
                x = m["example"]
                add(f"    {'For ' + x['input'] if x['input'] else 'It takes no arguments'}: your code gives {x['original']}, and the changed code "
                    + (x["changed"] if x["stops"] else f"gives {x['changed']}") + ".")
            else:
                add(f"    No example: {m.get('no_example') or e.get('no_inputs', 'none was found')}.")
        if any(m["verdict"] == SURVIVED and "example" in m for m in e["mutants"]):
            add("    The contract allows both results in each example above, so it doesn't say which is right.")
        same = [m for m in e["mutants"] if m["verdict"] == SAME]
        if same:
            add(f"  Not counted: {len(same)} that still pass{'es' if len(same) == 1 else ''}, but gave the same result on "
                f"{_inputs(e)}, so perhaps no change at all:")
            lines.extend(f"    - {m['says']}" for m in same)
        near = [m for m in e["mutants"] if m["verdict"] == CAUGHT_SAME]
        if near:
            add(f"  Not counted: {len(near)} rejected, but with the same result on {_inputs(e)}. "
                "There the tactic may just have given up:")
            lines.extend(f"    - {m['says']}" for m in near)
        for m in e["mutants"]:
            if m["verdict"] == UNDECIDED:
                add(f"  Undecided: {m['says']}. {m['detail'][:1].upper() + m['detail'][1:]}")
        if c["rejected"]:
            add(f"  Of the {c['rejected']} rejected, {c['rejected_and_shown_wrong']} broke the contract or safety on an input that this ran."
                + ("" if c["rejected"] == c["rejected_and_shown_wrong"] else " For the rest it knows only that no proof was found.")
                + (f" {c['rejected_by_safety_alone']} failed only a safety goal, such as an overflow." if c["rejected_by_safety_alone"] else ""))
        also = [f"{e[key]} {words}" for key, words in (("doesnt_compile", "didn't compile"), (
            "same_program", "compiled to the same program"), ("not_tried", "not tried")) if e[key]]
        add("  " + (f"Also: {', '.join(also)}. " if also else "") + f"Took {e['seconds']:.0f} s.")
    if unclaimed:
        add("")
        add("Not tested:")
        lines.extend(f"  {e['name']}  ({e['file']}:{e['line']}). {e.get('reason', 'This run stopped before it.')}" for e in unclaimed)
    add("")
    survivors = sum(e["counts"]["survived"] for e in result["functions"] if "counts" in e)
    if survivors:
        add(f"{survivors} change{'s' if survivors != 1 else ''} slipped through. For each, either the contract should say more, or you don't mind.")
    elif any("counts" in e for e in result["functions"]):
        add(("No change" if result["complete"] and not any(e["not_tried"] for e in result["functions"]) else "None of the changes tried")
            + " slipped through. That doesn't show that the contract says everything, only that none of these changes escapes it.")
    else:
        add("There was nothing to test.")
    add(f"A score is {result['score_means']}.")
    return "\n".join(lines).lstrip("\n")


def main(words: List[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="rattle-litewait doubt", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Makes small changes to the code of a project that verifies, and proves each changed version again. A change\n"
                    "that still passes is something that your contract doesn't say.",
        epilog="It works on a copy, and writes only .rattle-litewait/doubt.json here. Ctrl-C stops it, and shows what it has so far.\n"
               "Local crates in crates/ aren't changed: run it in crates/NAME for those. It needs a bundle with proofs.\n"
               "The exit code is 0 if it ran to the end, whatever it found, 1 if it couldn't, and 130 if it was stopped.\n\n"
               f"A score is {SCORE_MEANS}.")
    parser.add_argument("--function", metavar="NAME", help="try only this function, such as `sort` or `list::sort`")
    parser.add_argument("--max", metavar="N", type=int, default=100, help="try at most N changes (default: 100)")
    parser.add_argument("--timeout", metavar="SECONDS", type=int, default=60, help="how long one proof may take (default: 60)")
    parser.add_argument("--json", action="store_true", help="print the results as JSON")
    options = parser.parse_args(words)
    if options.max < 1 or options.timeout < 1:
        parser.error("--max and --timeout have to be at least 1")
    cli, home = os.environ.get("RATTLE_LITEWAIT"), os.environ.get("RATTLE_LITEWAIT_HOME")
    if not cli or not home:
        say("doubt: run this as `rattle-litewait doubt`")
        return 2

    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    folder = Path.cwd()
    doubt: Optional[Doubt] = None
    code = 0
    try:
        doubt = Doubt(folder, options, cli, Path(home))
        with tempfile.TemporaryDirectory(prefix="rattle-litewait-doubt-") as scratch:
            (Path(scratch) / "copy").mkdir()
            doubt.go(Path(scratch))
    except KeyboardInterrupt:
        say("\nStopped.")
        code = 130
    except (projects.ProjectError, SourceError, OSError) as error:
        say(f"rattle-litewait: {error}")
        return 1
    if doubt is None or not doubt.result["functions"]:
        return code or 1
    result = doubt.result
    for entry in result["functions"]:
        entry.pop("todo", None)
    result["seconds"] = round(time.monotonic() - doubt.started, 1)
    if projects.hashes(folder) != result["sources"]:
        doubt.note("The sources changed while this ran. These results are about how they were at its start.")
    (folder / RESULTS).parent.mkdir(exist_ok=True)
    (folder / RESULTS).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    say()
    print(json.dumps(result, indent=1, ensure_ascii=False) if options.json else write_text(result))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
