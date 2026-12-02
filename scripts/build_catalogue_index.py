#!/usr/bin/env python3
"""Build app/catalogue_index.json (the list of known product-name tokens) from your training data.

  python scripts/build_catalogue_index.py train_final_v3.jsonl [more.jsonl ...] [--raw pumps_extracted.jsonl]

Re-run it whenever the catalogue/training data changes, then restart (or /api/admin/reload) the server.
"""
import argparse, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.guard import mentions, norm   # noqa: E402

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("files", nargs="+"); ap.add_argument("--raw", nargs="*", default=[])
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "app" / "catalogue_index.json"))
    a = ap.parse_args()
    known, display = set(), {}
    # brands = capitalised first words of product names that start many product questions (Dayliff, Hach, Hunter ...)
    BR = {"dayliff","grundfos","pedrollo","dab","davey","rovatti","flowserve","hach","hunter","irritec","kohler","champion","rain","netafim","pentair","hayward","lorentz","franklin","calpeda","ebara","lowara","perkins","cummins","honda","yanmar","kipor","mitsubishi"}
    def add(text, brands):
        for tok, variants in mentions(text, brands):
            for v in variants:
                known.add(v); display.setdefault(v, tok if not v.startswith("N:") else tok)
    # rows that teach the model to DECLINE contain invented product names - they must not enter the index
    DECL = re.compile(r"can't find|not in (?:the|my) (?:product )?catalogue|no record of|don't have a product|not covered in the product catalogue|pricing, stock", re.I)
    skipped = 0
    for f in a.files:
        for line in open(f, encoding="utf-8"):
            if not line.strip(): continue
            msgs = json.loads(line)["messages"]
            if DECL.search(msgs[-1]["content"]): skipped += 1; continue
            for m in msgs:
                c = m["content"]; add(c.split("\n\n", 1)[1] if (m["role"] == "user" and "\n\n" in c[:700]) else c, BR)
    for f in a.raw:
        for line in open(f, encoding="utf-8"):
            if not line.strip(): continue
            r = json.loads(line); add(r["text"] if "text" in r else r["messages"][1]["content"], BR)
    json.dump({"known": sorted(known), "brands": sorted(BR), "display": {k: v for k, v in display.items() if len(k) >= 4 and not k.startswith("N:")}}, open(a.out, "w", encoding="utf-8"))
    print(f"{len(known)} known name tokens -> {a.out}  (ignored {skipped} decline rows)")

if __name__ == "__main__":
    main()
