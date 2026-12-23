"""Searches upstream's guide, reference, writing advice and list of messages, which are in docs/ beside this file."""

import math
import os
import re

PAGES = (("GUIDE.md", "Guide"), ("REFERENCE.md", "Reference"), ("WRITING.md", "Writing and proving Rattle"),
         ("ERRORS.md", "Messages and open goals"))
SHOWN = 3500   # characters of one section


def _words(text):
    return [it for it in re.findall(r"[^\W_]+|[≡×⊎→↦λℕℤ≤≥∷⊤⊥]", text.lower()) if len(it) > 1 or not it.isascii()]


def sections():
    """[{id, title, text}]: a page's headings, and each row of the table of messages, since a row is one message."""
    folder, found = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs"), []
    for file, page in PAGES:
        with open(os.path.join(folder, file), encoding="utf-8") as opened:
            lines = opened.read().split("\n")
        trail, title, body, in_code = [], page, [], False

        def close():
            text = "\n".join(body).strip()
            if text:
                found.append({"id": "%s-%d" % (file[:-3].lower(), len(found) + 1), "title": title, "text": text})
        for line in lines:
            in_code ^= line.startswith("```")
            heading = None if in_code else re.match(r"(#+) (.*)", line)
            if heading:
                close()
                level = len(heading.group(1))
                trail[level - 1:] = [heading.group(2)]
                title, body = " > ".join([page] + trail[1:]), []
            elif file == "ERRORS.md" and line.startswith("| ") and not line.startswith("| Seen"):
                seen, cause, write = (re.split(r"(?<!\\) \| ", line.strip("| ")) + ["", ""])[:3]
                found.append({"id": "errors-%d" % (len(found) + 1), "title": page,
                              "text": "Seen: %s\nCause: %s\nWrite: %s" % (seen, cause, write)})
            else:
                body.append(line)
        close()
    return found


def search(query, most=4):
    """The sections that fit a query best (BM25, with a heading's words counted three times)."""
    everything = sections()
    counts = []
    for it in everything:
        words = _words(it["title"]) * 3 + _words(it["text"])
        table = {}
        for word in words:
            table[word] = table.get(word, 0) + 1
        counts.append((table, len(words)))
    average = sum(size for _, size in counts) / len(counts)
    scored = []
    for it, (table, size) in zip(everything, counts):
        score = 0.0
        for word in set(_words(query)):
            holders = sum(1 for other, _ in counts if word in other)
            if word in table:
                weight = math.log(1 + (len(counts) - holders + 0.5) / (holders + 0.5))
                score += weight * table[word] * 2.5 / (table[word] + 1.5 * (0.25 + 0.75 * size / average))
        if score > 0:
            scored.append((score, it))
    scored.sort(key=lambda pair: -pair[0])
    return [it for _, it in scored[:most]]


def show(found, whole=False):
    parts = []
    for it in found:
        text = it["text"]
        if not whole and len(text) > SHOWN:
            text = text[:SHOWN] + "\n[%d more characters: ask for section %s]" % (len(text) - SHOWN, it["id"])
        parts.append("## %s  [section %s]\n%s" % (it["title"], it["id"], text))
    return "\n\n".join(parts)
