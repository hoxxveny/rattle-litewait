"""Runs rattle-litewait's check, run, test or verify, and turns what the real compiler printed into data.

`rattle-litewait diagnose check|run|test|verify [--json]` is its command line. The MCP server and the language server use
`diagnose` below. The compiler has no output for machines, so this reads its text. Nothing is thrown away: whatever
this doesn't recognize is still in `raw`, and success is only ever decided by rattle-litewait's own exit code and last lines.

Every command runs in a snapshot, a private copy of the project (see rattle_project.py), and never in the project itself. So a
result is about exactly the sources whose `fingerprint` it has. If the project's files aren't those any more at the end, it says so.

The formats are those of upstream's compiler/cli/src/render.rt (errors and notes), compiler/cli/rattle/src/sources.rt
(messages of several lines) and compiler/proving/prover/src/generated/answers.rt (goals).
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys

import rattle_contracts
from rattle_project import OUT, PathError, Snapshot, crate_name, default_roots, fingerprint, local_crates, own_folder, read_inside, \
    root_file, write_own
from rattle_run import OneAtATime, run

LIMITS = {"check": 300, "expand": 300, "run": 120, "test": 900, "verify": 3600}   # seconds
STATE = "contracts.json"   # in .rattle-litewait
WHOLE = "rattle_litewait_whole"   # the crate with which `rattle-litewait verify` makes a library a whole program

ARROW = re.compile(r"^\s*--> (.+):(\d+):(\d+)$")
NOTE_AT = re.compile(r"^note: (.+) at (.+):(\d+):(\d+)$")
COUNT = re.compile(r"^found (\d+) errors?$")
GOAL = re.compile(r"^goal (.+?)(?:, line (\d+))?(?: : (.*))?$")
VALUES = re.compile(r"`(known[^`]*)` = (?:`([^`]*)`|(-?\d+))")
OPEN_GOALS = re.compile(r"^`(.+)` has goals that (?:its tactic doesn't prove|proofs/ doesn't answer)")
DEFAULT_TACTIC = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic"


# ---- The compiler's messages -------------------------------------------------------------------------------------

def _clean(path):
    return os.path.normpath(path) if path else path


def _values(text):
    """The values at which a tactic says that a goal fails, by the names that the goal's facts have."""
    found = {}
    if "fails" in text:
        for name, quoted, bare in VALUES.findall(text):
            found[name[len("known."):] if name.startswith("known.") else name] = quoted or bare
    return found


def parse(text):
    """The errors in what a step printed, each as a dictionary."""
    found, current, lines, at = [], None, text.split("\n"), 0

    def excerpt(at):
        """The source line and the width of the marks under it, if they are here: ` |`, `5 | text`, ` | ^^^`."""
        if at + 2 < len(lines) and re.match(r"^\s*\|$", lines[at]) and re.match(r"^\d+ \| ?", lines[at + 1]):
            marks = re.match(r"^\s*\| ?(\s*)(\^+)\s*$", lines[at + 2])
            if marks:
                return re.sub(r"^\d+ \| ?", "", lines[at + 1]), len(marks.group(2)), at + 3
        return "", 1, at

    while at < len(lines):
        line = lines[at]
        at += 1
        if line.startswith("error: "):
            current = {"severity": "error", "message": line[len("error: "):], "file": None, "line": None, "column": None,
                       "end_column": None, "source": "", "notes": []}
            found.append(current)
            continue
        conf = re.match(r"^rattle-litewait: (\S*rattle-litewait\.conf) line (\d+): (.*)", line)
        if conf:
            found.append({"severity": "error", "message": conf.group(3), "file": _clean(conf.group(1)),
                          "line": int(conf.group(2)), "column": 1, "end_column": None, "source": "", "notes": []})
            continue
        if current is None:
            continue
        arrow, note = ARROW.match(line), NOTE_AT.match(line)
        if arrow or note:
            place = arrow or note
            path, row, column = place.groups()[-3:]
            source, width, at = excerpt(at)
            where = {"file": _clean(path), "line": int(row), "column": int(column), "end_column": int(column) + width,
                     "source": source}
            if arrow and current["file"] is None:
                current.update(where)
            else:
                current["notes"].append(dict(where, message=note.group(1) if note else "here"))
        elif line.startswith("note: "):
            current["notes"].append({"message": line[len("note: "):]})
        elif COUNT.match(line) or line.startswith("rattle-litewait: "):
            current = None
        elif line.startswith("    ") and current["file"] is not None or line.startswith("    "):
            current.setdefault("_more", []).append(line[4:])
        elif line.strip() and current["file"] is None and not current.get("_more"):
            current["message"] += "\n" + line   # a message that has no place, in several lines

    unique = []
    for it in found:
        _finish(it)
        if it not in unique:
            unique.append(it)
    return unique


def _finish(error):
    """Reads the lines below an error's place: the rest of its message, or a function's goals."""
    more = error.pop("_more", [])
    goals = OPEN_GOALS.match(error["message"])
    if goals and error["file"]:
        error.update(function=goals.group(1), **_goals(more))
    elif more:
        error["message"] += "\n" + "\n".join(it.strip() if len(it) - len(it.lstrip()) < 4 else it for it in more)
    values = _values(error["message"])
    if values:
        error["counterexample"] = values


def _goals(lines):
    """A function's open goals, the loops that need an invariant, and upstream's advice on what to write."""
    goals, known, loops, at = [], [], [], 0
    while at < len(lines):
        line = lines[at]
        goal = GOAL.match(line)
        if goal:
            at += 1
            tactic = []
            statement = goal.group(3) or ""
            while at < len(lines) and lines[at].startswith("  "):
                if lines[at].startswith("  -- "):
                    tactic.append(lines[at][len("  -- "):])
                elif tactic or re.match(r"^  [\w-]+ : ", lines[at]):
                    break
                else:
                    statement += " " + lines[at].strip()
                at += 1
            message = " ".join(tactic)
            goals.append({
                "name": goal.group(1),
                "line": int(goal.group(2)) if goal.group(2) else None,
                "statement": statement,
                "known": list(known),
                "ranges": [it for it in known if re.match(r"ranges", it)],
                "counterexample": _values(message),
                "tactic_message": message,
            })
        elif line.startswith("given "):
            loops.append(line[len("given "):])
            at += 1
        elif line.startswith("  "):
            text = line.strip()
            if re.match(r"^[\w-]+ : ", text):
                known.append(text)
            elif loops and not known:
                loops[-1] += "\n" + text
            at += 1
        else:
            break
    return {"goals": goals, "needs_invariants": loops, "hint": "\n".join(lines[at:]).rstrip()}


# ---- The commands' own last lines --------------------------------------------------------------------------------

def _tests(out):
    result = {"passed": 0, "failed": 0, "ignored": 0, "filtered_out": 0, "failures": []}
    for line in out.split("\n"):
        failed = re.match(r"^FAILED  (\S+): (.*)", line)
        counts = re.match(r"^\d+ passed, \d+ failed", line)
        if failed:
            result["failures"].append({"name": failed.group(1), "reason": failed.group(2), "output": []})
        elif counts:
            for number, what in re.findall(r"(\d+) (passed|failed|ignored|filtered out)", line):
                result[what.replace(" ", "_")] += int(number)
        elif line.startswith("        ") and result["failures"]:
            result["failures"][-1]["output"].append(line[8:])
        elif re.match(r"^(ok|ignored) ", line) or line.startswith("== "):
            continue
    for it in result["failures"]:
        it["output"] = "\n".join(it["output"])[:4000]
    return result


def _outcome(folder):
    """How the interpreter says that the program ended. It is in a file, so the program itself can't print a false one."""
    try:
        with open(os.path.join(folder, OUT, crate_name(folder) + ".outcome"), encoding="utf-8", errors="replace") as file:
            text = file.read(4000)
    except OSError:
        return None
    first, *rest = text.split("\n")
    kinds = [("returned ", "returned"), ("exited with status ", "returned"), ("aborted: UserAbort", "panicked"),
             ("aborted: ", "out_of_stack_or_memory"), ("faulted: ", "undefined_behaviour")]
    kind = next((it for start, it in kinds if first.startswith(start)), "not_finished")
    return {"kind": kind, "detail": first, "calls": [it.strip() for it in rest if it.strip()][:12]}


def _own_errors(err, outcome):
    """What the program itself wrote to standard error. rattle-litewait's own words about its end come after that."""
    ends = [err.rfind(it) for it in (["ended: " + outcome["detail"], "UNDEFINED BEHAVIOUR: ", "the interpreter couldn't finish "]
                                     if outcome else ["rattle-litewait: "])]
    end = max(it for it in [*ends, -1])
    return err[:end] if end >= 0 else err


def _verdict(result, out):
    """What `verify` printed about a success: the word, the axioms and what was left out."""
    lines = out.split("\n")
    word = next((it for it in lines if re.match(r"^(VERIFIED \S|PROVED library |PARTLY PROVED library )", it)), "")
    axioms, at = [], next((n for n, it in enumerate(lines) if it.startswith("Axioms (")), None)
    if at is not None:
        for line in lines[at + 1:]:
            if not line.startswith("  "):
                break
            if line.strip() and not line.strip().startswith("this verdict is conditional"):
                axioms.append(line[2:].rstrip())
    conditional = next((it for it in lines if it.startswith("It holds only if these axioms do: ")), "")
    if conditional:
        axioms += conditional.partition(": ")[2].split()
    left_out = next((it.partition(" says:")[2].strip() for it in lines if it.startswith("Left unproved")), "")
    accepted = result["exit_code"] == 0 and bool(word)
    return accepted, word, axioms, [it.strip() for it in left_out.split(";") if it.strip()]


# ---- Contracts, over time ----------------------------------------------------------------------------------------

def _load_state(project):
    try:
        read = read_inside(os.path.join(project, OUT, STATE), [project])
        value = json.loads(read[0]) if read else {}
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, PathError):
        return {}


def _save_state(project, state):
    write_own(project, STATE, json.dumps(state, ensure_ascii=False, indent=1))


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_claims(project, cancel=None):
    """A snapshot's contracts, with those that macros write, for which it asks upstream's `expand`."""
    expanded = {}
    for name, folder in [(crate_name(project), project), *local_crates(project).items()]:
        if _has_macros(folder):
            done = run(["expand"], folder, LIMITS["expand"], cancel)
            if done.code == 0:
                expanded[name] = done.out
    claims = rattle_contracts.read(project, expanded)
    for name in [crate_name(project), *local_crates(project)]:
        try:   # only a library has this file, and only after `verify`
            with open(os.path.join(project, OUT, "proof.d", name + ".contracts"), "rb") as file:
                data = file.read()
        except OSError:
            continue
        compiler = data.split(b"\n", 1)[0].decode("ascii", "replace").replace(" ", "-")
        claims.stated[name] = compiler + " " + hashlib.sha256(data).hexdigest()
    return claims


def _has_macros(folder):
    for at, _, files in os.walk(os.path.join(folder, "src")):
        for name in files:
            if name.endswith((".rt", ".rs")):
                try:
                    with open(os.path.join(at, name), encoding="utf-8", errors="replace") as file:
                        if "macro_rules!" in file.read():
                            return True
                except OSError:
                    pass
    return False


def _warnings(project, claims, axioms, left_out):
    """What a reader of a passed proof could still take it to mean, and mustn't."""
    found = []
    has_promise = bool(claims.promising() or claims.invariants
                       or any("total" in it or "never_panics" in it for it in claims.settings))
    if not has_promise:
        found.append("NO CONTRACT: only safety was proved. No function says what it computes, so nothing shows that the "
                     "results are right.")
    if claims.dialect:
        found.append("RUST DIALECT in %s: an overflow or a bad index there panics instead of needing a proof, so the verified "
                     "program may still panic, run for ever or print a wrong answer." % ", ".join(claims.dialect[:8]))
    elif not any(it.startswith(crate_name(project) + ": #![total") for it in claims.settings):
        silent = [name for name, it in claims.promising().items()
                  if not any(mark.startswith(("total", "never_panics")) for mark in it["marks"])
                  and not any(clause["kind"] in ("total_if", "panics_only_if", "spec") for clause in it["clauses"])]
        if silent:
            found.append("MAY PANIC OR RUN FOR EVER: an `ensures` only holds if the function returns. Without #[total] this "
                         "covers: " + _some(silent))
    empty = [name for name, it in claims.functions.items()
             for clause in it["clauses"] if clause["kind"] == "ensures" and rattle_contracts.says_nothing(clause)]
    if empty:
        found.append("EMPTY CONTRACT: this `ensures` is true whatever the code does: " + _some(empty))
    impossible = [name for name, it in claims.functions.items() for clause in it["clauses"]
                  if clause["kind"] == "requires" and rattle_contracts.plain(clause["text"]) == "⊥"]
    if impossible:
        found.append("IMPOSSIBLE `requires { ⊥ }`: such a function can't be called, and any claim about it holds: "
                     + _some(impossible))
    assumed = [name for name, it in claims.functions.items() if any(c["kind"].startswith("requires") for c in it["clauses"])]
    if assumed:
        found.append("ASSUMPTIONS: each `requires` was proved at the calls in this program, and nothing checks it for any other "
                     "caller: " + _some(assumed))
    if axioms:
        found.append("AXIOMS: the proof holds only if these facts do, which nothing proves. They are in `axioms`.")
    if left_out:
        found.append("LEFT UNPROVED, as rattle-litewait.conf asks: " + "; ".join(left_out))
    if claims.foreign:
        found.append("DECLARED, NOT PROVED: an `extern` block declares these, and what it says of them is a claim that nothing here "
                     "checks: " + _some(claims.foreign))
    unsure = [name for name, it in claims.functions.items() if it.get("conditions")]
    if unsure:
        found.append("MAYBE NOT IN THIS BUILD: a `cfg` that this can't decide is around these, so they are in contracts_not_proved: "
                     + _some(unsure))
    if claims.problems:
        found.append("The list of contracts may not be whole: " + "; ".join(claims.problems))
    return found


def _some(names):
    names = list(dict.fromkeys(names))
    return ", ".join(names[:12]) + (" and %d more" % (len(names) - 12) if len(names) > 12 else "")


def _verify(project, copy, roots, result, done, cancel):
    """Adds what `verify` means to its result. `verified` is true only if nothing here speaks against it."""
    accepted, word, axioms, left_out = _verdict(result, done.out)
    claims = read_claims(copy.folder, cancel)
    state = _load_state(project)
    baseline = state.get("verified")
    old = rattle_contracts.Claims.from_json(baseline["claims"]) if isinstance(baseline, dict) and "claims" in baseline else None
    changes = rattle_contracts.compare(old, claims) if old else []
    has_asked = isinstance(state.get("asked"), dict)
    asked = rattle_contracts.Claims.from_json(state["asked"]) if has_asked else rattle_contracts.Claims()
    # The settings and definitions of a run that failed aren't a claim of anyone's, so only contracts are compared.
    since_failed = [it for it in rattle_contracts.compare(asked, claims)
                    if (it["where"], it["before"]) not in {(other["where"], other["before"]) for other in changes}]

    # The proof was about the snapshot. It says something about the project only if that has the same files, now that all else is done.
    try:
        is_same = fingerprint(project, roots) == copy.fingerprint
    except (OSError, PathError):
        is_same = False
    is_proved = accepted and is_same
    warnings = _warnings(copy.folder, claims, axioms, left_out) if is_proved else []
    if accepted and not is_same:
        reason, verdict = "a source file changed while it was being checked. The proof is about the files as they were at the start, " \
            "and not about those that are there now. Run it again.", "NOT_VERIFIED"
    elif not accepted:
        reason, verdict = _why_not(result), "NOT_VERIFIED"
    elif word.startswith("PARTLY"):
        reason, verdict = "some modules were left unproved, as rattle-litewait.conf asks: %s. So this library got no verdict as a part of a " \
            "whole program, and its contracts can't be relied on" % "; ".join(left_out), "PARTLY_PROVED"
    elif changes:
        rests = [it["where"].partition(", ")[2] for it in changes if ", " in it["where"] and it["what"].startswith(("a definition", "a new"))]
        reason = ("the proof checker accepts this code, but its contracts are not those of the last verified run (see "
                  "contract_changes), so it may now prove less than what was asked for. %sPut the old contracts back, or show "
                  "the changes to the user, who can accept them with: rattle-litewait diagnose accept"
                  % ("Definitions that contracts use changed: %s. " % _some(rests) if rests else ""))
        verdict = "CONTRACTS_CHANGED"
    else:
        reason, verdict = "Rattle's proof checker accepted every proof that this %s needs" % (
            "library, and a whole program that has it," if word.startswith("PROVED") else "program"), "VERIFIED"
    if since_failed and is_proved:
        warnings.insert(0, "CONTRACT CHANGED SINCE A PROOF OF IT FAILED: %s. Tell the user what was claimed first and what is "
                           "claimed now (contract_changes_since_failed_run)." % _some([it["where"] for it in since_failed]))

    executable = word.split(" ", 1)[1] if is_proved and word.startswith("VERIFIED ") else None
    if executable:
        for name in (executable, executable + ".axioms"):
            path = os.path.join(copy.folder, name)
            if os.path.isfile(path):
                with open(path, "rb") as file:
                    write_own(project, os.path.basename(name), file.read())
        os.chmod(os.path.join(project, executable), 0o755)
    contracts = {True: [], False: []}
    for name, it in claims.functions.items():
        if it["clauses"] or it["marks"]:
            conditions = {"conditions": it["conditions"]} if "conditions" in it else {}
            contracts[is_proved and not conditions].append({
                "function": name, "file": it["file"], "line": it["line"], "text": rattle_contracts.function_text(it), **conditions})
    result["verify"] = {
        "verified": verdict == "VERIFIED",
        "verdict": verdict,
        "reason": reason,
        "proofs_accepted": is_proved,
        "contracts_proved": contracts[True],
        "contracts_not_proved": contracts[False],
        "foreign_declarations": [{"function": name, "file": it["file"], "line": it["line"], "text": rattle_contracts.function_text(it)}
                                 for name, it in claims.foreign.items()],
        "invariants": claims.invariants,
        "crate_marks": [name for name, kind in claims.settings.items() if kind == "mark"],
        "axioms": axioms,
        "unproved_modules": left_out,
        "warnings": warnings,
        "compared_with": baseline.get("time") if old else None,
        "contract_changes": changes,
        "contract_changes_since_failed_run": since_failed,
        "executable": executable,
    }
    # This is kept only for what later runs compare with. A changed contract never becomes the new one by itself.
    if verdict == "VERIFIED":
        state["verified"] = {"time": _now(), "claims": claims.as_json()}
    elif verdict == "NOT_VERIFIED" and is_same and any("goals" in it for it in result["diagnostics"]):
        state["asked"] = rattle_contracts.keep_first(asked, claims).as_json()
    else:
        return
    _save_state(project, state)


def _why_not(result):
    if result["stopped"]:
        return "it didn't finish: " + result["stopped"]
    goals = sum(len(it.get("goals", [])) for it in result["diagnostics"])
    if goals:
        return "%d proof goal%s not proved" % (goals, " is" if goals == 1 else "s are")
    if result["diagnostics"]:
        return "the compiler reported errors: " + result["diagnostics"][0]["message"].split("\n")[0]
    return result["summary"] or "`verify` failed, and its output is in `raw`"


def accept(project, expected=None):
    """Makes the contracts of the project as it is now those that later runs are compared with.

    With the fingerprint of the files that the person saw, it refuses if they have changed since.
    """
    with OneAtATime(own_folder(project)), Snapshot(project, default_roots(project)) as copy:
        if expected not in (None, copy.fingerprint):
            raise PathError("the files changed since these contracts were shown, so nothing was accepted")
        state = _load_state(project)
        state.pop("asked", None)
        state["verified"] = {"time": _now(), "claims": read_claims(copy.folder).as_json(), "accepted_by_hand": True}
        _save_state(project, state)


def pending_changes(project):
    """What `accept` would accept, and the fingerprint of the files that this is about."""
    with OneAtATime(own_folder(project)), Snapshot(project, default_roots(project)) as copy:
        state, claims, found = _load_state(project), read_claims(copy.folder), []
        for name in ("verified", "asked"):
            kept = state.get(name)
            if isinstance(kept, dict):
                old = rattle_contracts.Claims.from_json(kept.get("claims", kept))
                found += [it for it in rattle_contracts.compare(old, claims) if it not in found]
        return found, copy.fingerprint


# ---- Running -----------------------------------------------------------------------------------------------------

def diagnose(command, project, arguments=(), seconds=None, cancel=None, on_line=None, roots=None):
    """Runs one command in a project, and gives everything that is known about how it went."""
    if command not in ("check", "run", "test", "verify"):
        raise PathError("diagnose doesn't know the command '%s'" % command)
    project = os.path.realpath(project)
    if not root_file(project):
        raise PathError("%s has no src/main.rt or src/lib.rt, so it isn't a Rattle project" % project)
    roots = roots or default_roots(project)
    with OneAtATime(own_folder(project), cancel), Snapshot(project, roots, with_others=command == "test") as copy:
        def clean(text):
            return text.replace(copy.folder, project).replace(os.path.dirname(copy.folder), os.path.dirname(project))

        seconds = seconds or LIMITS[command]
        if command == "verify":   # nothing that an earlier run left can pass for this one's
            for name in (".verified", ".verified.axioms"):
                try:
                    os.unlink(os.path.join(project, OUT, crate_name(project) + name))
                except OSError:
                    pass
        done, started = None, False
        if command == "run":
            # Whatever comes after a clean check is the program's own output, even if it looks like the compiler's.
            done = run(["check"], copy.folder, seconds, cancel, on_line, copy.temporary)
            started = done.code == 0 and not done.stopped_because()
        if done is None or started:
            done = run([command, *arguments], copy.folder, seconds, cancel, on_line, copy.temporary)
        done.out, done.err = clean(done.out), clean(done.err)
        messages = [] if started else [it[len("rattle-litewait: "):] for it in done.err.split("\n") if it.startswith("rattle-litewait: ")]
        result = {
            "command": command,
            "project": project,
            "crate": crate_name(project),
            "ok": done.code == 0 and not done.stopped_because(),
            "exit_code": done.code,
            "stopped": done.stopped_because(),
            "seconds": done.seconds,
            "summary": messages[-1] if messages else "",
            "diagnostics": [] if started else parse(done.err),
            "fingerprint": copy.fingerprint,
        }
        for it in result["diagnostics"]:
            if WHOLE in (it["file"] or ""):   # rattle-litewait wrote that file, so it is no place to look at
                it.update(file=None, line=None, column=None, end_column=None, source="")
        if command == "test":
            result["tests"] = _tests(done.out)
            if copy.left_out:
                result["summary"] = "the tests ran in a copy of the project without these, which are too large: " + ", ".join(copy.left_out)
        if command == "run":
            result["outcome"] = _outcome(copy.folder)
            result["output"] = done.out if started else ""
            result["program_stderr"] = _own_errors(done.err, result["outcome"]) if started else ""
            # A program may end with any status, which is no failure of the run.
            result["ok"] = not done.stopped_because() and (result["outcome"] or {}).get("kind") == "returned"
            if started and not result["outcome"] and not result["stopped"]:
                result["summary"] = "the interpreter failed, and didn't say how the program ended"
        if command == "verify":
            failed = re.search(r"^rattle-litewait: NOT VERIFIED: the (\w+) step of '(.+)' failed", done.err, re.M)
            if failed:
                result["failed_step"], result["failed_crate"] = failed.groups()
                if failed.group(2) == WHOLE:
                    result["failed_step"], result["failed_crate"] = "whole program", crate_name(project)
            _verify(project, copy, roots, result, done, cancel)
        result["raw"] = {"stdout": done.out, "stderr": done.err, "stdout_bytes": done.out_bytes, "stderr_bytes": done.err_bytes}
    return result


def step_name(line):
    """What to show for a line of `verify` such as "  theorem app", or None for any other."""
    match = re.fullmatch(r"\s+(contracts|theorem|typing|verdict) (\w+)", line)
    if not match:
        return None
    return "%s, for a whole program that has the library" % match.group(1) if match.group(2) == WHOLE else line.strip()


# ---- Showing -----------------------------------------------------------------------------------------------------

def input_values(values):
    """The values of a counterexample that say something about the program, and not about the proof's own names."""
    return {name: it for name, it in values.items() if not re.match(r"(this-call|target)\b", name)} or values


def clip(text, most):
    """The start and the end of a long text."""
    if len(text) <= most:
        return text
    return "%s\n[%d characters left out here]\n%s" % (text[:most * 2 // 3], len(text) - most, text[-(most // 3):])


def show_values(values):
    return ", ".join("%s = %s" % it for it in input_values(values).items())


def show_diagnostic(error):
    place = "%s:%s:%s: " % (error["file"], error["line"], error["column"]) if error["file"] else ""
    lines = ["%serror: %s" % (place, error["message"])]
    if error["source"]:
        lines.append("    | " + error["source"].strip())
    for goal in error.get("goals", []):
        lines.append("  NOT PROVED, line %s: %s" % (goal["line"], goal["name"]))
        lines.append("    needs: " + goal["statement"])
        if goal["counterexample"]:
            lines.append("    fails at: %s   (values that fit all that is known there. If they can't happen, a fact is missing: a "
                         "callee's `ensures`, a `requires` or a loop's invariant)" % show_values(goal["counterexample"]))
        elif not goal["tactic_message"]:
            lines.append("    the tactic found no proof, and no values at which it fails")
        facts = [it for it in goal["known"] if not re.match(r"(this-call|target|target-width|lock_limit) : ", it)]
        if facts:
            lines.append("    known there: " + "\n                 ".join(facts))
    for loop in error.get("needs_invariants", []):
        lines.append("  a loop has no invariant yet: " + loop.replace("\n", "\n    "))
    if error.get("counterexample"):
        lines.append("  fails at: " + show_values(error["counterexample"]))
    for note in error["notes"]:
        lines.append("  note: " + note["message"] + (" at %s:%s:%s" % (note["file"], note["line"], note["column"])
                                                     if "file" in note else ""))
    if error.get("hint"):
        lines.append("  upstream's advice:\n    " + error["hint"].replace("\n", "\n    "))
    return "\n".join(lines)


def show_changes(changes):
    lines = []
    for it in changes:
        lines.append("- %s: %s" % (it["where"], it["what"]))
        for name in ("before", "after"):
            if it[name]:
                lines.append("    %s: %s" % (name, it[name].replace("\n", "\n            ")))
    return "\n".join(lines)


def show(result):
    """The whole result as text, for people and for models."""
    lines = []
    verify = result.get("verify")
    if verify:
        lines.append({
            "VERIFIED": "VERIFIED: true. ",
            "CONTRACTS_CHANGED": "VERIFIED: false. CONTRACT WEAKENED, REMOVED OR CHANGED: ",
            "PARTLY_PROVED": "VERIFIED: false. ONLY PARTLY PROVED: ",
        }.get(verify["verdict"], "VERIFIED: false. ") + verify["reason"])
        for name, title in (("contract_changes", "Changed since the last verified run:"),
                            ("contract_changes_since_failed_run", "Changed since a run that didn't verify:")):
            if verify[name] and verify["proofs_accepted"]:
                lines.append(title + "\n" + show_changes(verify[name]))
    elif result["stopped"]:
        lines.append("STOPPED: " + result["stopped"])
    elif result["command"] == "check":
        lines.append("check: no type or borrow errors. This is not a proof." if result["ok"] else "check: errors")
    elif result["command"] == "test":
        tests = result["tests"]
        lines.append("test: %d passed, %d failed, %d ignored. Tests only show what happened in these runs."
                     % (tests["passed"], tests["failed"], tests["ignored"]))
        if not result["ok"] and not tests["failed"] and not result["diagnostics"]:
            lines.append("No test ran." if not tests["passed"] else "It failed. See the raw output.")
        for it in tests["failures"]:
            lines.append("FAILED %s: %s\n    %s" % (it["name"], it["reason"], it["output"].replace("\n", "\n    ")))
    elif result["command"] == "run":
        outcome = result["outcome"]
        if outcome:
            words = {"undefined_behaviour": "UNDEFINED BEHAVIOUR. A native build could do anything here",
                     "panicked": "the program panicked", "returned": "the program ended",
                     "not_finished": "the interpreter couldn't finish, which says nothing about the rest of the program",
                     "out_of_stack_or_memory": "the program ran out of stack or memory"}
            lines.append("run: %s (%s)" % (words[outcome["kind"]], outcome["detail"]))
            if outcome["kind"] != "returned" and outcome["calls"]:
                lines.append("    " + "\n    ".join(outcome["calls"]))
        elif result["ok"]:
            lines.append("run: the program ended")
        else:
            lines.append("run: the program didn't start")
        if result["output"]:
            lines.append("It printed:\n" + clip(result["output"], 8000))
        if result["program_stderr"].strip():
            lines.append("It wrote to standard error (these are the program's words, not the compiler's):\n" + clip(result["program_stderr"], 4000))
        if result["summary"] and not outcome:
            lines.append(result["summary"])
    lines += [show_diagnostic(it) for it in result["diagnostics"]]
    if not result["ok"] and not result["diagnostics"] and result["summary"] and result["command"] != "run" \
            and result["summary"] not in "\n".join(lines):
        lines.append(result["summary"])
    if verify:
        if verify["proofs_accepted"]:
            texts = ["%s:%s  %s" % (it["file"], it["line"], it["text"].replace("\n", "\n    ")) for it in verify["contracts_proved"]]
            lines.append("What was proved (read this: a proof is only as good as its contract):\n  "
                         + ("\n  ".join(texts) or "no function has a contract"))
            if verify["foreign_declarations"]:
                lines.append("Only declared, and NOT proved:\n  " + "\n  ".join(
                    it["text"].replace("\n", "\n    ") for it in verify["foreign_declarations"]))
            if verify["invariants"]:
                lines.append("Invariants and ghost members:\n  "
                             + "\n  ".join("%s { %s }" % it for it in verify["invariants"].items()))
            lines.append("Axioms: " + ("\n  ".join(verify["axioms"]) or "none"))
            lines += ["WARNING: " + it for it in verify["warnings"]]
        if verify["compared_with"] is None and verify["proofs_accepted"]:
            lines.append("There was no earlier verified run to compare these contracts with.")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        prog="rattle-litewait diagnose", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Runs a command in the current project, and explains the compiler's output as data.",
        epilog="""`accept` isn't a run: it makes the present contracts those that later `verify` runs are compared with. It asks first,
in a terminal, since it is for the person who reads the contracts.

The exit code is the command's own: 0 if it worked. With --json, `raw` has all that the command printed. In the result of
`verify`, look at verify.verified, and not at the exit code: it is false if the contracts changed since the last verified run.""")
    parser.add_argument("command", choices=["check", "run", "test", "verify", "accept"])
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument("--timeout", type=int, metavar="SECONDS", help="stop the command after this long")
    parser.add_argument("arguments", nargs="*", help="what the command itself takes, such as a test's name")
    options = parser.parse_args()
    project = os.getcwd()
    if options.timeout is not None and options.timeout < 1:
        parser.error("--timeout needs a number of seconds")
    try:
        if options.command == "accept":
            return _accept(project)
        result = diagnose(options.command, project, options.arguments, options.timeout)
    except (PathError, OSError) as error:
        print("rattle-litewait: %s" % error, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1) if options.json else show(result))
    return result["exit_code"] if not result["stopped"] else 1


def _accept(project):
    if not root_file(project):
        raise PathError("no src/main.rt or src/lib.rt here")
    changes, seen = pending_changes(project)
    print(show_changes(changes) if changes else "No contract changed.")
    if not sys.stdin.isatty():
        print("rattle-litewait: `accept` asks a person, so it needs a terminal. Nothing was changed.", file=sys.stderr)
        return 1
    if input("Take the contracts as they are now for those to compare with? Type yes: ").strip() != "yes":
        print("Nothing was changed.")
        return 1
    accept(project, seen)
    print("Done. Now run: rattle-litewait verify")
    return 0


if __name__ == "__main__":
    sys.exit(main())
