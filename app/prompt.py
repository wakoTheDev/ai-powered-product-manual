
import re

_SPECIAL = re.compile(r"<(?:start_of_turn|end_of_turn|bos|eos|pad)>")

def clean(text: str) -> str:
    """Users must not be able to inject template control tokens."""
    return _SPECIAL.sub("", text).strip()

def approx_tokens(text: str) -> int:
    return int(len(text) / 3.2) + 4

def build_messages(system_prompt: str, turns: list[dict], context_tokens: int, reserve: int) -> list[dict]:
    turns = [{"role": t["role"], "content": clean(t["content"])} for t in turns]
    if not turns or turns[0]["role"] != "user" or turns[-1]["role"] != "user":
        raise ValueError("conversation must start and end with a user message")
    if any(t["role"] != ("user" if i % 2 == 0 else "assistant") for i, t in enumerate(turns)):
        raise ValueError("messages must alternate user / assistant")
    budget = context_tokens - reserve - approx_tokens(system_prompt)
    cost = lambda ts: sum(approx_tokens(t["content"]) + 8 for t in ts)
    while len(turns) > 1 and cost(turns) > budget:
        turns = turns[2:]
    if cost(turns) > budget:                         # a single enormous message: keep its tail
        keep = max(200, int(budget * 3.2))
        turns[0]["content"] = turns[0]["content"][-keep:]
    out = [dict(t) for t in turns]
    out[0]["content"] = system_prompt + "\n\n" + out[0]["content"]
    return out

def render(messages: list[dict], bos: bool) -> str:
    s = "<bos>" if bos else ""
    for m in messages:
        s += f"<start_of_turn>{'model' if m['role'] == 'assistant' else 'user'}\n{m['content'].strip()}<end_of_turn>\n"
    return s + "<start_of_turn>model\n"
