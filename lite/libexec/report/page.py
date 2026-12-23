# SPDX-License-Identifier: Apache-2.0
"""Turns what `report` found into one HTML page with no script, no link to the network and no image. Everything that
comes from a project goes through `esc`, and the page's own policy forbids scripts too."""
import html
import re
import unicodedata
from typing import Any, Dict, List

STYLE = """
:root{--paper:#fff;--ink:#1a2027;--soft:#55606c;--rule:#cfd5dc;--tint:#f4f6f8;--state:#1c6338;--gap:#8a4b00}
.bad{--state:#a11d1d}.old{--state:#8a4b00}.part{--state:#8a4b00}
@media (prefers-color-scheme:dark){
:root{--paper:#14181d;--ink:#e4e8ec;--soft:#a3adb8;--rule:#38414b;--tint:#1c2229;--state:#7fcf9c;--gap:#e5b36a}
.bad{--state:#ff9b93}.old{--state:#e5b36a}.part{--state:#e5b36a}}
*{box-sizing:border-box}
html{color-scheme:light dark;-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:1.0625rem/1.55 Charter,"Bitstream Charter","Sitka Text",Cambria,serif}
.page{max-width:66rem;margin:0 auto;padding:2.5rem 1.5rem 4rem}
code,pre{font-family:ui-monospace,"Cascadia Mono","SF Mono",Menlo,Consolas,"DejaVu Sans Mono",monospace;font-size:.86em}
pre{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.5}
code{overflow-wrap:anywhere}
a{color:inherit}
a:focus-visible{outline:3px solid var(--state);outline-offset:2px}
.skip{position:absolute;left:-99rem}.skip:focus{left:1rem;top:1rem;background:var(--paper);padding:.5rem}
h1{font-size:1.25rem;font-weight:400;margin:0}
h2{font-size:1.6rem;line-height:1.25;margin:3.5rem 0 .6rem;font-weight:600}
h3{font-size:1.15rem;margin:2.2rem 0 .4rem;font-weight:600}
h4{font-size:1rem;margin:1.1rem 0 .2rem;font-weight:600}
p,ul{margin:.5rem 0;max-width:44rem}ul{padding-left:1.2rem}li{margin:.25rem 0}
.state{border-left:.6rem solid var(--state);padding:.2rem 0 .3rem 1.4rem;margin:1.2rem 0 1.6rem}
.word{color:var(--state);font-size:clamp(2.6rem,9vw,5rem);line-height:1.02;font-weight:700;letter-spacing:-.02em;margin:0}
.state p:last-child{margin-bottom:0;font-size:1.15rem}
.soft{color:var(--soft)}.small{font-size:.92rem}
nav ul{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:.2rem 1.6rem;max-width:none}
.fn{border-top:1px solid var(--rule);padding-top:.2rem}
.fn>pre,.block{background:var(--tint);padding:.7rem .9rem;margin:.5rem 0}
table{border-collapse:collapse;width:100%;margin:.8rem 0}
th,td{text-align:left;vertical-align:top;padding:.6rem 1.2rem .6rem 0;border-top:1px solid var(--rule)}
th{font-weight:600}thead th{border-top:0;padding-bottom:.3rem}
.hash{overflow-wrap:anywhere}.hash code{font-size:.8rem}
.facing{table-layout:fixed}.facing td:first-child,.facing th:first-child{width:46%}
.facing p{margin:0 0 .3rem}.facing ul{margin:0}
.gap{color:var(--gap);font-weight:600}
@media (max-width:42rem){.facing,.facing tbody,.facing tr,.facing td,.facing thead,.facing th{display:block;width:auto!important}
.facing thead{position:absolute;left:-99rem}.facing td{padding-right:0}.facing td+td{border-top:0;padding-top:0}.page{padding:1.5rem 1rem 3rem}}
@media print{:root{--paper:#fff;--ink:#000;--soft:#333;--rule:#999;--tint:#fff}.page{max-width:none;padding:0}nav,.skip{display:none}
body{font-size:10.5pt}h2,h3,h4{break-after:avoid}tr,.state{break-inside:avoid}.fn>pre,.block{border:1px solid var(--rule)}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}@page{margin:18mm}}
"""


def esc(text: Any) -> str:
    """Escaped for HTML, with each character that could hide or reorder text written out as a number."""
    said = "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") else f"\\u{{{ord(c):x}}}"
                   for c in str(text))
    return html.escape(said, quote=True)


def prose(text: Any) -> str:
    """Escaped, with `names` as code."""
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", esc(text))


def items(lines: List[Any]) -> str:
    return "<ul>" + "".join(f"<li>{prose(line)}</li>" for line in lines) + "</ul>" if lines else ""


def plural(count: int, one: str, many: str = "") -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


STATES = {
    "VERIFIED": ("", "Rattle checked the proofs of this program, and gave it a verdict. The contracts below hold for every input that "
                     "they allow, given the assumptions below."),
    "PROVED": ("", "Rattle checked the proofs of this library. The contracts below hold for every input that they allow, given the "
                   "assumptions below. Some checks only run on a whole program, so rely on them only through a program that verifies."),
    "PARTLY PROVED": ("part", "Rattle checked the proofs of this library, apart from the modules that it is told to leave out. Those are "
                              "listed under the assumptions."),
    "STALE": ("old", "The files or the tools have changed since the run that passed. That run says nothing about how they are now."),
    "NOT VERIFIED": ("bad", "Nothing on this page is proved.")}


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def clause_row(clause: Dict[str, Any]) -> str:
    if clause.get("english"):
        lines = [sentence(x) for x in clause["english"]]
        said = f"<p>{prose(lines[0])}</p>" if len(lines) == 1 else "<ul>" + "".join(f"<li>{prose(x)}</li>" for x in lines) + "</ul>"
    else:
        said = f"<p class=\"gap\">Not put in English. Read it as written.</p><p class=\"small\">Why: {prose(clause.get('why', ''))}</p>"
    names = f"<p class=\"small soft\">Uses {', '.join(_name(n) for n in clause['names'])}</p>" if clause.get("names") else ""
    return (f"<tr><td><pre>{esc(clause['clause'])} {{ {esc(clause['text'])} }}</pre></td>"
            f"<td><p class=\"small soft\">{prose(clause['means'])}:</p>{said}{names}</td></tr>")


def _name(name: str) -> str:
    """A name that a contract takes from elsewhere. Those in specs/ are shown further down."""
    return f"<a href=\"#words\"><code>{esc(name)}</code></a>" if name.startswith("specs.") else f"<code>{esc(name)}</code>"


def function_block(f: Dict[str, Any], holds: bool, number: int, doubt: Dict[str, Any]) -> str:
    out = [f"<section class=\"fn\" aria-labelledby=\"f{number}\"><h3 id=\"f{number}\"><code>{esc(f['name'])}</code></h3>",
           f"<p class=\"small soft\">{esc(f['file'])}, line {f['line']}</p>", f"<pre>{esc(f['signature'])}</pre>"]
    if f["comment"]:
        out.append(f"<p>The author's comment, which nothing checks: “{prose(f['comment'])}”</p>")
    if "unproved_module" in f:
        out.append(f"<p class=\"gap\">NOT PROVED: this project leaves its module, <code>{esc(f['unproved_module'])}</code>, out of the proof.</p>")
        holds = False
    if f["clauses"]:
        out.append("<table class=\"facing\"><thead><tr><th scope=\"col\">Contract, as written</th><th scope=\"col\">In plain English</th>"
                   "</tr></thead><tbody>" + "".join(clause_row(c) for c in f["clauses"]) + "</tbody></table>")
    if f["promises"]:
        out.append(f"<h4>{'Also proved' if holds else 'Also claimed, but not proved'}</h4>" + items(f["promises"]))
    if f["not_claimed"]:
        out.append("<h4>Not claimed</h4>" + items(f["not_claimed"]))
    entry = doubt.get((f["name"], f["file"]))
    if entry and holds:
        out.append(doubt_line(entry))
    return "\n".join(out) + "</section>"


def doubt_line(entry: Dict[str, Any]) -> str:
    survivors = [m for m in entry["mutants"] if m["verdict"] == "survived"]
    if entry["score"] is None:
        return ""
    text = f"<h4>How much the contract pins down</h4><p>We changed the code in small ways and proved it again. The proof rejected {entry['score']}% of the changes that count."
    if not survivors:
        return text + " None slipped through.</p>"
    lines = []
    for m in survivors:
        example = m.get("example")
        line = f"The contract would still hold if {m['says']}."
        if example:
            line += (f" {'For ' + example['input'] if example['input'] else 'With no arguments'}, the code gives {example['original']}, and the "
                     f"changed code {example['changed'] if example['stops'] else 'gives ' + str(example['changed'])}.")
        lines.append(line)
    more = f"<p>And {plural(len(lines) - 8, 'more')}, in <code>.rattle-litewait/doubt.json</code>.</p>" if len(lines) > 8 else ""
    return text + f" {plural(len(survivors), 'change')} slipped through, so the contract doesn't say:</p>" + items(lines[:8]) + more


def write_page(facts: Dict[str, Any]) -> str:
    status, run, bundle = facts["status"], facts["run"], facts["bundle"]
    css, lead = STATES[status]
    holds = status in ("VERIFIED", "PROVED", "PARTLY PROVED")
    if status == "VERIFIED" and facts["unproved"]:
        lead += " Some modules were left out of the proof. They are listed under the assumptions."
    current = facts["doubt"].get("results", {}).get("functions", []) if facts["doubt"]["state"] == "current" else []
    doubt = {(e["name"], e["file"]): e for e in current if "counts" in e}
    kind = "program" if facts["is_program"] else "library"
    out: List[str] = []
    add = out.append
    add(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{esc(status)}: {esc(facts['crate'])}, a proof report</title><style>{STYLE}</style></head>
<body class="{css}"><a class="skip" href="#promises">Go to the contracts</a><div class="page">
<header><h1>Proof report for the {kind} <strong>{esc(facts['crate'])}</strong></h1>
<div class="state"><p class="word">{esc(status)}</p><p>{prose(run.get('why', '') + ' ' + lead if run.get('why') else lead)}</p></div>
<p class="small soft">{'The last run that passed was on' if run.get('is_recorded') else '<code>rattle-litewait verify</code> ran for this page on'} {esc(_date(run['date']))}.
{esc(facts['version'])}. This page is about the files whose hashes are at its end, and says nothing of later ones.</p>
<nav aria-label="On this page"><ul><li><a href="#promises">The contracts</a></li><li><a href="#limits">What is not claimed</a></li>
<li><a href="#rests">What this rests on</a></li>{'<li><a href="#words">Definitions</a></li>' if facts['definitions'] else ''}<li><a href="#hashes">Versions and hashes</a></li></ul></nav></header><main>""")

    if status == "STALE":
        add("<section aria-labelledby=\"changed\"><h2 id=\"changed\">What changed</h2>" + items([f"`{c}`" for c in run.get("changed", [])])
            + "<p>Run <code>rattle-litewait report</code> again to check the files as they are.</p></section>")
    if status == "NOT VERIFIED" and (run.get("goals") or run.get("message")):
        add(problems(run))

    title = "What each public function promises" if holds else "What the contracts say, without proof"
    add(f"<section aria-labelledby=\"promises\"><h2 id=\"promises\">{title}</h2>"
        "<p>On the left is the contract as the author wrote it. On the right is our reading of it, made by fixed rules. If they seem to differ, "
        "the left one counts.</p>")
    if not facts["functions"]:
        add("<p>There is no public function here, so there is nothing that others can rely on.</p>")
    for number, f in enumerate(facts["functions"]):
        add(function_block(f, holds, number, doubt))
    if facts["types"]:
        add("<h3>What every value of these types keeps to</h3><table class=\"facing\"><thead><tr><th scope=\"col\">Invariant, as written</th>"
            "<th scope=\"col\">In plain English</th></tr></thead><tbody>" + "".join(
                clause_row({"clause": f"{t['type']}: {t['name']}", "text": t["text"], "means": "Code that is proved keeps this true",
                            "english": t["english"], "why": t.get("why", "")}) for t in facts["types"]) + "</tbody></table>")
    if facts["internal"]:
        add("<h3>Inside the crate</h3><p>These functions aren't public. Their contracts help to prove the ones above.</p>")
        add("".join(f"<div class=\"block\"><pre>{esc(f['signature'])}\n" + "\n".join(
            f"    {esc(c['clause'])} {{ {esc(c['text'])} }}" for c in f["clauses"]) + "</pre></div>" for f in facts["internal"]))
    if facts["silent"]:
        add(f"<p>{plural(facts['silent'], 'other function')} that {'is' if facts['silent'] == 1 else 'are'} not public "
            f"{'has' if facts['silent'] == 1 else 'have'} no contract.</p>")
    add("</section>")

    add("<section aria-labelledby=\"limits\"><h2 id=\"limits\">What is not claimed</h2>" + items(limits(facts)) + "</section>")
    add("<section aria-labelledby=\"rests\"><h2 id=\"rests\">What this rests on</h2>" + assumptions(facts) + "</section>")

    if facts["definitions"]:
        add("<section aria-labelledby=\"words\"><h2 id=\"words\">Definitions</h2><p>A contract that says <code>specs.name</code> means what these files "
            "define. They are part of what you have to read, as a wrong definition makes a wrong promise. They are written in AnTT, "
            "Rattle's proof language.</p>")
        for d in facts["definitions"]:
            add(f"<h3><code>{esc(d['file'])}</code></h3><div class=\"block\"><pre>{esc(d['text'].rstrip())}</pre></div>")
        add("</section>")

    rows = [("Compiler (SHA-256)", bundle["compiler_sha256"]), ("Bundle", bundle.get("name") or "not recorded"),
            ("Upstream commit", bundle.get("upstream_commit") or "not recorded"),
            ("Bundle's manifest (SHA-256)", bundle.get("manifest_sha256") or "there is none"),
            ("List of the logic's hashes (SHA-256)", bundle.get("logic_hashes_sha256") or "there is none"),
            ("All the sources together (SHA-256)", run["sources_sha256"])]
    add("<section aria-labelledby=\"hashes\"><h2 id=\"hashes\">Versions and hashes</h2>")
    if bundle.get("manifest_compiler_sha256") and bundle["manifest_compiler_sha256"] != bundle["compiler_sha256"]:
        add("<p class=\"gap\">The compiler isn't the one that the bundle's manifest names.</p>")
    add("<table><tbody>" + "".join(f"<tr><th scope=\"row\">{esc(a)}</th><td class=\"hash\"><code>{esc(b)}</code></td></tr>" for a, b in rows)
        + "</tbody></table><h3>Source files</h3><p>The hash of all of them is that of this list as <code>sha256sum</code> would print it, sorted by "
        "name.</p><table><thead><tr><th scope=\"col\">File</th><th scope=\"col\">SHA-256</th></tr></thead><tbody>" + "".join(
            f"<tr><td><code>{esc(n)}</code></td><td class=\"hash\"><code>{esc(h)}</code></td></tr>" for n, h in sorted(run["sources"].items()))
        + "</tbody></table></section>")
    add(f"</main><footer class=\"small soft\"><p>Written on {esc(_date(facts['date']))} by <code>rattle-litewait report</code>. Rattle Litewait is unofficial, and "
        "isn't made by Anthropic. This page is a summary by a program, not an audit.</p></footer></div></body></html>")
    return "\n".join(out) + "\n"


def _date(text: str) -> str:
    found = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}(.*)", str(text))
    return f"{found.group(1)} at {found.group(2)} (UTC{'' if found.group(3) in ('Z', '+00:00') else found.group(3)})" if found else str(text)


def problems(run: Dict[str, Any]) -> str:
    out = ["<section aria-labelledby=\"open\"><h2 id=\"open\">What went wrong</h2>"]
    if run["goals"]:
        out.append(f"<p>Rattle was left with {plural(len(run['goals']), 'open goal')}. An open goal is a fact that it needs and has no proof of. "
                   "Either the code or its contract is wrong, or the proof is missing.</p><table><thead><tr><th scope=\"col\">Function</th>"
                   "<th scope=\"col\">Goal</th><th scope=\"col\">What it has to show</th></tr></thead><tbody>")
        out += [f"<tr><td><code>{esc(g['function'])}</code></td><td><code>{esc(g['goal'])}</code>{', line ' + esc(g['line']) if g['line'] else ''}</td>"
                f"<td><pre>{esc(g['claim'])}</pre></td></tr>" for g in run["goals"]]
        out.append("</tbody></table>")
    cut = f"<p>{run['message_cut']} more lines were left out.</p>" if run.get("message_cut") else ""
    out.append(f"<h3>The whole message</h3><div class=\"block\"><pre>{esc(run['message'])}</pre></div>{cut}</section>")
    return "\n".join(out)


def limits(facts: Dict[str, Any]) -> List[str]:
    shown = facts["functions"]
    bare = [f["name"] for f in shown if not any(c["clause"].split()[0] in ("ensures", "ensures*", "spec", "always", "canceled") for c in f["clauses"])]
    forever = [f["name"] for f in shown if any(x.startswith("It may run forever") for x in f["not_claimed"])]
    panics = [f["name"] for f in shown if any(x.startswith("It may panic") for x in f["not_claimed"])]
    naming = lambda names: ", ".join(f"`{n}`" for n in names)
    out = ["That the contracts say what you want. The proof shows that the code does what they say, and only that."]
    if bare:
        out.append(f"Anything about what these give or change, as they have no `ensures`: {naming(bare)}.")
    if forever:
        out.append(f"That these ever finish: {naming(forever)}.")
    if panics:
        out.append(f"That these don't panic, which stops the program: {naming(panics)}.")
    out.append("That it won't run out of stack or memory. That can stop it at any call, whatever a contract says.")
    out.append("Anything about its speed, how much memory it takes, or what leaks through timing.")
    if facts["tests"]:
        out.append(f"Anything about its {plural(len(facts['tests']), 'test')}. `verify` doesn't run or prove them.")
    else:
        out.append("Anything from tests. It has none, and `verify` wouldn't run them.")
    if not facts["is_program"]:
        out.append("Safety, if code that isn't proved calls it. Only proved callers are known to meet each `requires`.")
    for one in facts["unread"]:
        out.append(f"What this report couldn't read. {one}")
    state = facts["doubt"]["state"]
    if state == "none":
        out.append("How much of the code's behaviour the contracts pin down. `rattle-litewait doubt` hasn't measured that here.")
    elif state != "current":
        out.append("How much of the code's behaviour the contracts pin down. The results of `rattle-litewait doubt` here are about other sources"
                   " or another compiler, so they aren't shown.")
    elif not facts["doubt"]["results"].get("complete"):
        out.append("All that `rattle-litewait doubt` might find. It was stopped before its end, and this page shows what it had by then.")
    elif facts["doubt"]["results"].get("only") or any(e.get("not_tried") for e in facts["doubt"]["results"]["functions"]):
        out.append("All that `rattle-litewait doubt` might find. Its last run was limited to some of the functions or changes.")
    return out


def assumptions(facts: Dict[str, Any]) -> str:
    out: List[str] = []
    axioms, status = facts["axioms"], facts["status"]
    out.append("<h3>Axioms</h3>")
    if axioms:
        out.append("<p>These facts are assumed without proof. If one is false, nothing here holds.</p>" + items([f"`{a}`" for a in axioms]))
    elif axioms is not None and status != "STALE":
        out.append("<p>None. The run listed no axiom.</p>")
    else:
        listed = ", ".join(f"<code>{esc(a)}</code>" for a in facts["conf_axioms"])
        out.append("<p>There is no passing run of these files to list them. " + (
            f"The project's settings allow {listed}.</p>" if listed else "The project's settings allow none.</p>"))
    out.append("<h3>Parts with no proof</h3>")
    left = [f"In {'this crate' if c == 'this crate' else f'the crate `{c}`'}, its settings leave out {', '.join(f'`{m}`' for m in ms)}."
            for c, ms in facts["unproved"].items()]
    if facts["foreign"]:
        left.append("Code in another language, which no proof covers: " + ", ".join(f"`{x}`" for x in facts["foreign"]) + ".")
    out.append(items(left) if left else "<p>The project's settings leave out no module, and this report found no foreign code.</p>")
    if facts["crates_below"]:
        out.append("<h3>Other crates of this project</h3><p>The same run proved " + ", ".join(f"<code>{esc(c)}</code>" for c in facts["crates_below"])
                   + ". This page doesn't show their contracts. For those, run <code>rattle-litewait report</code> in each one's folder.</p>")
    out.append("<h3>The standard library</h3><p>Its proofs weren't checked by this run. They came already checked in the bundle, so this trusts "
               "whoever made that. The hashes below name the bundle's list of its files. This page didn't compare the files with it; "
               "<code>rattle-litewait doctor</code> does.</p>")
    out.append("<h3>The tools and the machine</h3>" + items([
        "AnTT, the proof checker, and the logic that says what a program does",
        "Rattle's front end, which turns the source and its contracts into what is proved. Its authors know of bugs there.",
        "The compiler that ran. Its bytes aren't themselves proved.",
        "A model of the processor (x86-64-v3) and of Linux, and that nothing else changes the program's memory",
    ]) + "<p>Upstream's <code>rattle/docs/THREAT_MODEL.md</code> has the whole list, with the known holes.</p>")
    return "\n".join(out)
