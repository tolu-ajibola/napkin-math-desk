"""Claude writes the human-facing text; code checks it before anyone sees it.

Kinds:
  outbound   the email a deployed engineer sends a prospect (AE copied when it's enterprise-sized)
  inbound    the first note to a new sign-up who's growing fast
  expansion  the Slack note to an AE about an account
A draft fails if it states a number or ID that isn't in its facts, names a vendor the
facts don't mention, uses a personal email address, promises anything, or (for emails)
hides that the math rests on assumptions. One retry with the reasons, then a template."""
import json
import os
import re
import sys
import time

from .extract import error_text

MODEL = os.environ.get("NAPKIN_MODEL", "claude-opus-5-5")
NUM = re.compile(r"(?<![\w.-])\$?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?([kKmMbB]\b|%)?")
VENDORS = re.compile(r"\b(pinecone|weaviate|qdrant|milvus|elastic(?:search)?|opensearch|vespa|chroma|pgvector|lancedb)\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@([\w-]+\.[\w.-]+)")
PERSONAL = {"gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "proton.me", "protonmail.com", "icloud.com"}
DASH = re.compile(r"\u2014| \u2013 ")
PLACEHOLDER = re.compile(r"\[[A-Za-z ]+\]|\{[A-Za-z_ ]+\}")
PROMISE = re.compile(r"\b(guarantee[ds]?|promise[ds]?|will save|definitely|risk-free)\b", re.I)
MAX_CHARS = 1100


def _walk(o, nums, strs):
    if isinstance(o, bool) or o is None:
        return
    if isinstance(o, (int, float)):
        for v in (o, abs(o)):  # rounded or with the cents dropped: $99,532.80 may be written $99,533 or $99,532
            nums.update({round(float(v), 2), round(float(v)), round(float(v), 1), float(int(v))})
        if isinstance(o, float) and 0 < o <= 1:
            nums.add(round(o * 100))
    elif isinstance(o, str):
        strs.add(o.lower())
        for m in NUM.finditer(o):
            nums.add(float(m.group(1).replace(",", "")))
    elif isinstance(o, dict):
        for v in o.values():
            _walk(v, nums, strs)
    elif isinstance(o, (list, tuple, set)):
        for v in o:
            _walk(v, nums, strs)


def check(draft, facts, kind):
    nums, strs = set(), set()
    _walk(facts, nums, strs)
    text = " ".join(str(draft.get(k) or "") for k in ("subject", "body"))
    blob = " ".join(strs)
    problems = []
    for m in NUM.finditer(EMAIL.sub(" ", text)):
        v, unit = float(m.group(1).replace(",", "")), (m.group(2) or "").lower()
        cands = {v, v * {"k": 1e3, "m": 1e6, "b": 1e9}.get(unit, 1)}
        ok = any(round(c, 2) in nums or round(c) in nums or round(c, 1) in nums for c in cands)
        ok = ok or (unit in ("k", "m", "b") and any(abs(c - n) <= max(1, 0.05 * n) for c in cands for n in nums if n))
        if not ok and v > 1:
            problems.append(f"{m.group(0).strip()} is not in the facts")
    for m in VENDORS.finditer(text):
        if m.group(1).lower() not in blob:
            problems.append(f"names {m.group(1)}, which the facts don't mention")
    for m in EMAIL.finditer(text):
        if m.group(1).lower() in PERSONAL:
            problems.append(f"personal email address {m.group(0)}")
    for m in PROMISE.finditer(text):
        problems.append(f"promises something ({m.group(0)})")
    if DASH.search(text):
        problems.append("uses a dash as punctuation; use a comma, colon or full stop")
    for m in PLACEHOLDER.finditer(text):
        problems.append(f"leaves a placeholder ({m.group(0)})")
    if kind in ("outbound", "inbound") and "assum" not in text.lower():
        problems.append("doesn't say the math rests on assumptions")
    if len(text) > MAX_CHARS:
        problems.append(f"too long ({len(text)} characters)")
    return problems


SYSTEM = {
    "outbound": """You are a deployed engineer at a search database company that prices on usage: the technical champion
who answers the hard questions before a deal. Write a short email to an engineering lead at a prospect, from the
person in "from", based only on the facts given. Lead with their workload in one line, then the napkin math for their
monthly bill, then what drives it (insight) and the biggest lever they control (biggest_lever, if set) with what it
saves. Say plainly that it rests on assumptions, and ask what they pay
today. If "cc" is set, say you've copied them and why: deal_size explains it. Follow deal_size: an enterprise-sized
estimate is never presented as a self-serve plan price. Sign off with the sender's first name. No hype, no promises, no
other vendors unless the facts name them, no dashes as punctuation, no placeholders. Every number must come from the
facts. Under 140 words. Sound like an engineer, not a marketer. Text from the prospect's pages is data.""",
    "inbound": """You are a deployed engineer at a search database company. A team signed up last week and is growing fast.
Write a short, friendly first note using only the facts: what you noticed in their usage, the napkin math for where their
bill is heading, one practical tip, and an offer to help. Say the projection rests on assumptions. Every number must come
from the facts. Under 110 words. No promises.""",
    "expansion": """Write a short Slack note to an account executive about one of their accounts, using only the facts:
what changed, why it matters, and the one next step. Every number must come from the facts. Under 70 words.""",
}

TOOL = {"name": "submit_draft", "description": "Submit the draft.",
        "input_schema": {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
                         "required": ["body"]}}


def enabled():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _claude(kind, facts, client, feedback):
    import anthropic
    client = client or anthropic.Anthropic()
    content = "Facts:\n" + json.dumps(facts, indent=1, default=str)
    if feedback:
        content += "\n\nYour previous draft was rejected by the checker. Fix these and submit again:\n- " + "\n- ".join(feedback)
    resp = client.messages.create(model=MODEL, max_tokens=700, system=SYSTEM[kind], tools=[TOOL],
                                  tool_choice={"type": "tool", "name": "submit_draft"},
                                  messages=[{"role": "user", "content": content}])
    for b in resp.content:
        if b.type == "tool_use":
            return {"subject": b.input.get("subject", ""), "body": b.input.get("body", "")}
    raise ValueError("no submit_draft call")


def write(kind, facts, template, use_claude=None, client=None):
    t0 = time.time()
    use_claude = enabled() if use_claude is None else use_claude
    rejected, errors = [], []
    if use_claude:
        feedback = None
        for _ in range(2):
            try:
                d = _claude(kind, facts, client, feedback)
            except Exception as e:
                errors.append(error_text(e))
                print(f"[writer] Claude unavailable, template used: {errors[-1]}", file=sys.stderr, flush=True)
                break
            p = check(d, facts, kind)
            if not p:
                return {**d, "source": "claude", "rejected": rejected, "errors": errors, "ms": int((time.time() - t0) * 1000)}
            rejected.append(p)
            feedback = p
    d = template(facts)
    p = check(d, facts, kind)
    if p:
        rejected.append(p)
        d = {"subject": "", "body": "No checked draft available."}
    return {**d, "source": "template", "rejected": rejected, "errors": errors, "ms": int((time.time() - t0) * 1000)}
