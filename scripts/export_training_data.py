#!/usr/bin/env python3
"""Turn REVIEWED feedback into training data for the next fine-tuning round.

  python scripts/export_training_data.py [--data data]

Nothing is exported unless a reviewer decided on it in the app's review queue:
  * 'corrected'  -> the reviewer's expected answer replaces the model answer
  * 'approved'   -> the model answer was confirmed correct as it stands
  * 'dismissed' and still-pending items are NOT exported.
Writes (in the data folder):
  new_train.jsonl      ready to append to your training file ({"messages":[...]} with the system prompt in the first user turn)
  review_needed.jsonl  'unsatisfied' answers nobody has reviewed yet
Always spot-check new_train.jsonl before training.
"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = (ROOT / "app" / "system_prompt.txt").read_text(encoding="utf-8").strip()

def read(p: Path):
    out = []
    if p.exists():
        for ln in p.read_text(encoding="utf-8").splitlines():
            try: out.append(json.loads(ln))
            except ValueError: pass
    return out

def with_prompt(turns):
    turns = [dict(t) for t in turns]; turns[0]["content"] = SYSTEM + "\n\n" + turns[0]["content"]; return turns

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default=str(ROOT / "data")); a = ap.parse_args()
    d = Path(a.data)
    items = {}
    for r in read(d / "feedback.jsonl"):
        if r.get("event") == "reason":
            if r["id"] in items: items[r["id"]]["reason"] = r["reason"]
        elif "messages" in r:
            items[r["id"]] = {"id": r["id"], "rating": r["rating"], "reason": None, "messages": r["messages"]}
    for r in read(d / "chats.jsonl"):
        if "id" in r: items[r["id"]] = {"id": r["id"], "rating": None, "reason": None, "messages": r["messages"]}
    decisions = {r["id"]: r for r in read(d / "reviews.jsonl")}
    good, pending = [], []
    for i in items.values():
        dec = decisions.get(i["id"]); t = i["messages"]
        if dec is None:
            if i["rating"] == "down": pending.append({"id": i["id"], "reason": i["reason"], "messages": t})
        elif dec["action"] == "correct" and dec.get("correction"):
            good.append({"messages": with_prompt(t[:-1] + [{"role": "assistant", "content": dec["correction"]}])})
        elif dec["action"] == "approve":
            good.append({"messages": with_prompt(t)})
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "new_train.jsonl", "w", encoding="utf-8") as f:
        for r in good: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(d / "review_needed.jsonl", "w", encoding="utf-8") as f:
        for r in pending: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(good)} reviewed examples -> {d/'new_train.jsonl'} | {len(pending)} unsatisfied answers still waiting for review -> {d/'review_needed.jsonl'}")

if __name__ == "__main__":
    main()
