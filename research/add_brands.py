"""Add brands from research/brands/<file>.json that the database does not have yet.

Unlike merge_brands.py this never rebuilds or removes anything: existing brands stay as
they are, only new names are appended (a name that is already an alias is skipped).

    python3 research/add_brands.py world-gaps.json
Then rebuild the photo vocabulary: ingest/brand_words.py and ingest/text_index.py.
"""
import json
import sys

from merge_brands import ROOT, SRC, fix, norm


def compact(b):
    return {"n": b["name"], "a": b["aliases"][:6], "p": b.get("parent", ""), "c": b.get("country", ""), "ci": b.get("city", ""),
            "y": b.get("founded", ""), "d": b.get("designer", ""), "s": b["segment"], "t": b["tags"][:6], "$": b.get("priceTier", ""),
            "st": b.get("status", ""), "av": b.get("archiveValue", ""), "w": b["website"], "ig": b["instagram"],
            "f": b["fakeStoreWarning"], "cf": b["confidence"], "no": b.get("notes", "")[:140]}


def main(files):
    full, app = ROOT / "research" / "brands.json", ROOT / "prototype" / "brands.json"
    F, A = json.loads(full.read_text()), json.loads(app.read_text())
    names = {norm(b["n"]) for b in A} | {norm(b["name"]) for b in F}
    aliases = {norm(a): b["n"] for b in A for a in b["a"]}
    added = []
    for f in files:
        for b in json.loads((SRC / f).read_text()):
            b = fix(b, f)
            k = norm(b["name"])
            if k in names:
                continue
            if k in aliases:
                print(f"skip {b['name']}: already an alias of {aliases[k]}")
                continue
            b["aliases"] = [a for a in b["aliases"] if norm(a) not in names and norm(a) not in aliases]
            names.add(k)
            F.append(b)
            A.append(compact(b))
            added.append(b["name"])
    full.write_text(json.dumps(F, ensure_ascii=False, indent=1))
    app.write_text(json.dumps(A, ensure_ascii=False, separators=(",", ":")))
    print(f"added {len(added)}, total {len(A)}")


if __name__ == "__main__":
    main(sys.argv[1:])
