#!/usr/bin/env python3
"""
check_offenses.py

Checks the Offense Finder data (assets/offenses/) against the statute text the site
already has (assets/codes/<CODE>/ch/<chapter>.json). Run it after editing any dataset:

    python tools/check_offenses.py

For every offense it checks that:
  * the section exists in the site's copy of the code;
  * every level, mental state, and tag is one defined in assets/offenses/index.json;
  * an offense with "mental": [] (the statute names no culpable mental state; the page shows it under
    every mental-state filter, per PC 6.02(b)-(c)) really has none in its (a) subsection -- warning only;
  * every grade's citation (e.g. "(e)(4)(C)") resolves to a real subsection, and that the
    subsection -- or a parent of it -- actually says that level ("state jail felony",
    "Class B misdemeanor", ...) or, for a "+1" enhancement, "next higher category";
  * an enhancement's "from" levels are levels the offense actually has.

Optional grade fields the check understands:
  match  regex used instead of the level words (for "one category lower", "25 years", ...)
  lc     check the level against this subsection instead of the cited one (e.g. capital
         murder circumstances cite (a)(n) but the "capital felony" words are in (b))
  sec    the cite is in a different section of the same code (an enhancement defined elsewhere,
         e.g. HSC 481.134 drug-free zones); an empty cite means the whole section
  A "#n" after a marker picks its n-th occurrence -- for sections where the Legislature passed
  two conflicting versions of the same subsection, e.g. "(b)#2(3)".

Nothing is written. Exit code 1 if any ERROR was found (warnings don't fail).
"""
from pathlib import Path
import json, re, sys

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "assets" / "offenses"
CODES = ROOT / "assets" / "codes"

LEVEL_WORDS = {
    "C": r"class c misdemeanor", "B": r"class b misdemeanor", "A": r"class a misdemeanor",
    "SJF": r"state jail felony", "F3": r"felony of the third degree", "F2": r"felony of the second degree",
    "F1": r"felony of the first degree", "CAP": r"capital felony",
    "TM": r"punishable by|punished by a fine|is a misdemeanor|offense that is a misdemeanor",
    "+1": r"next higher category|increased by one degree|punishable for the next higher",
}
MENTAL_WORDS = {"intentionally": r"intentional|with (the )?intent|intends?\b", "knowingly": r"know",
                "recklessly": r"reckless", "criminal negligence": r"negligen|reasonable person"}


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def resolve(lines, cite):
    """Return the chain of statute lines for '(e)(4)(C)': [line (e), line (4), line (C)], or None.
    An empty cite returns the whole section. Sections with an unnumbered lead-in paragraph have their
    first numbered level one deeper, so a failed lookup is retried one level down."""
    toks = re.findall(r"(\([A-Za-z0-9-]+\))(?:#(\d+))?", cite)
    if not cite.strip():
        return list(lines)
    if not toks:
        return None
    return _resolve(lines, toks, 0) or _resolve(lines, toks, 1)


def _resolve(lines, toks, base):
    chain, i = [], 0
    for depth, (tok, nth) in enumerate(toks, start=base):
        found, skip = None, int(nth or 1) - 1
        while i < len(lines):
            _, d, text = lines[i]
            if chain and d < depth:          # walked out of the parent without finding it
                break
            if d == depth and text.startswith(tok):
                if skip:
                    skip -= 1
                    i += 1
                    continue
                found = lines[i]
                i += 1
                break
            # a depth-0 line like "(g)(1) ..." carries two markers at once
            if depth > base and d == depth - 1 and chain and text.startswith(chain[-1][2][:len(chain[-1][2].split(' ')[0])] + tok):
                found = lines[i]
                i += 1
                break
            i += 1
        if not found:
            return None
        chain.append(found)
    return chain


def main():
    index = load(DATA / "index.json")
    levels = {l["id"] for l in index["levels"]} | {"+1"}
    mentals = {m["id"] for m in index["mental"]}
    tags = {t["id"] for g in index["tagGroups"] for t in g["tags"]}
    errors, warnings, n_off, n_grades = [], [], 0, 0
    used_tags = set()

    for ds in index["datasets"]:
        data = load(DATA / ds["file"])
        for off in data["offenses"]:
            n_off += 1
            code, sec = off.get("code", data["code"]), off["sec"]
            ch = off.get("ch", sec.split(".")[0])
            where = f"{ds['file']} {code} {sec}"
            chfile = CODES / code / "ch" / f"{ch}.json"
            if not chfile.exists():
                errors.append(f"{where}: no statute file {chfile.relative_to(ROOT)}")
                continue
            items, seen = {}, {}
            for i in load(chfile)["items"]:   # a section number enacted more than once becomes "32.56#2", "32.56#3", ...
                if "n" in i:
                    seen[i["n"]] = seen.get(i["n"], 0) + 1
                    items[i["n"] if seen[i["n"]] == 1 else f'{i["n"]}#{seen[i["n"]]}'] = i
                    if seen[i["n"]] == 1: items[f'{i["n"]}#1'] = i
            if sec not in items:
                errors.append(f"{where}: section not found in {chfile.relative_to(ROOT)}")
                continue
            lines = items[sec]["l"]
            full = " ".join(x[2] for x in lines).lower()

            for m in off.get("mental", []):
                if m not in mentals:
                    errors.append(f"{where}: unknown mental state '{m}'")
                elif not re.search(MENTAL_WORDS[m], full):
                    warnings.append(f"{where}: mental state '{m}' doesn't appear in the statute text (check mentalNote)")
            if not off.get("mental"):
                lead = " ".join(x[2] for x in lines if x[1] == 0 and x[2].startswith("(a)")).lower() or full
                if re.search(r"intentionally|knowingly|recklessly|criminal negligence", lead):
                    warnings.append(f"{where}: mental is empty but the statute's (a) names a mental state")
            for t in off.get("tags", []):
                used_tags.add(t)
                if t not in tags:
                    errors.append(f"{where}: unknown tag '{t}' (add it to index.json tagGroups)")

            have = {g["lvl"] for g in off["grades"] if g["lvl"] != "+1"}
            for g in off["grades"]:
                n_grades += 1
                lvl = g["lvl"]
                if lvl not in levels:
                    errors.append(f"{where} {g.get('cite')}: unknown level '{lvl}'")
                    continue
                glines = lines
                if g.get("sec"):
                    gitems = items
                    if g["sec"] not in items:   # another chapter of the same code (e.g. TC 542.401 general penalty)
                        other = CODES / code / "ch" / f"{g['sec'].split('.')[0]}.json"
                        gitems = {i.get("n"): i for i in load(other)["items"] if "n" in i} if other.exists() else {}
                    if g["sec"] not in gitems:
                        errors.append(f"{where}: grade section {g['sec']} not found")
                        continue
                    glines = gitems[g["sec"]]["l"]
                chain = resolve(glines, g.get("cite", ""))
                if chain is None:
                    errors.append(f"{where}: citation {g.get('sec', '') + g.get('cite', '')!r} not found in the statute")
                    continue
                if g.get("lc"):
                    chain = resolve(glines, g["lc"])
                    if chain is None:
                        errors.append(f"{where}: level citation {g['lc']!r} not found in the statute")
                        continue
                text = " ".join(x[2] for x in chain).lower()
                words = g.get("match") or LEVEL_WORDS[lvl]
                if not re.search(words, text):
                    errors.append(f"{where} {g['cite']}: cited text doesn't say {lvl} ({words})")
                for m in g.get("m", []):
                    if m not in mentals:
                        errors.append(f"{where} {g['cite']}: unknown grade mental state '{m}'")
                if lvl == "+1":
                    for f in g.get("from", []):
                        if f not in have and not g.get("rel"):   # rel: graded relative to a predicate offense
                            warnings.append(f"{where} {g['cite']}: enhancement 'from' level {f} isn't one of this offense's grades")
                    if not g.get("from"):
                        errors.append(f"{where} {g['cite']}: enhancement has no 'from' levels")

    unused = tags - used_tags
    print(f"Checked {n_off} offenses, {n_grades} grade lines in {len(index['datasets'])} dataset(s).")
    if unused:
        print(f"  note: tags defined but not used yet: {', '.join(sorted(unused))}")
    for w in warnings:
        print("  WARNING", w)
    for e in errors:
        print("  ERROR  ", e)
    print("OK" if not errors else f"{len(errors)} error(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
