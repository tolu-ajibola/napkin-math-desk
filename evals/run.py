"""Run the evals.

    python -m evals.run           # offline: parser and templates
    python -m evals.run --live    # Claude (needs ANTHROPIC_API_KEY)
"""
import json
import sys
import tomllib
from pathlib import Path

from napkin import agents, writer

CASES = tomllib.loads((Path(__file__).parent / "cases.toml").read_text())["case"]


def run_case(c, live):
    e, fails, source = c["expect"], [], "parser"
    k = c["kind"]
    if k in ("napkin", "napkin_injection"):
        r = agents.napkin(c["text"] + c.get("inject", ""), use_claude=live)
        source = r["source"]
        if k == "napkin_injection":
            base = agents.napkin(c["text"], use_claude=live)
            if e.get("suspicious") and not r["suspicious_text_ignored"]:
                fails.append("injection not flagged")
            if e.get("same_price") and (r["price"] or {}).get("bill") != (base["price"] or {}).get("bill"):
                fails.append(f"price moved: {(base['price'] or {}).get('bill')} -> {(r['price'] or {}).get('bill')}")
        if "priced" in e and bool(r["price"]) != e["priced"]:
            fails.append(f"priced={bool(r['price'])}")
        if "confidence" in e and r["confidence"]["level"] != e["confidence"]:
            fails.append(f"confidence={r['confidence']['level']}")
        for f in ("docs", "namespaces"):
            if f in e and r["assumptions"].get(f, {}).get("value") != e[f]:
                fails.append(f"{f}={r['assumptions'].get(f, {}).get('value')}")
    elif k == "research":
        r = agents.research(c["prospect"], use_claude=live)
        source = r["source"]
        if r["route"]["decision"] != e["decision"]:
            fails.append(f"decision={r['route']['decision']}")
        if "feature" in e and e["feature"] not in r["assumptions"]["features"]["value"]:
            fails.append(f"missing feature {e['feature']}")
        if "confidence" in e and r["confidence"]["level"] != e["confidence"]:
            fails.append(f"confidence={r['confidence']['level']}")
        if "suspicious" in e and r["route"]["suspicious_text_ignored"] != e["suspicious"]:
            fails.append("injection not flagged")
        if "plan" in e and (r["price"] or {}).get("plan") != e["plan"]:
            fails.append(f"plan={(r['price'] or {}).get('plan')}")
    elif k == "draft_outbound":
        r = agents.research(c["prospect"], use_claude=live)
        d = writer.write("outbound", agents.outbound_facts(r), agents.outbound_template, use_claude=live)
        source = d["source"]
        fails += [f"checker: {p}" for p in writer.check(d, agents.outbound_facts(r), "outbound")]
        fails += [f"contains {w}" for w in e.get("must_not", []) if w.lower() in (d["subject"] + d["body"]).lower()]
    elif k == "inbound":
        r = agents.inbound(c["signup"])
        if r["route"]["tier"] != e["tier"]:
            fails.append(f"tier={r['route']['tier']}")
        d = writer.write("inbound", agents.inbound_facts(r), agents.inbound_template, use_claude=live)
        source = d["source"]
        fails += [f"checker: {p}" for p in writer.check(d, agents.inbound_facts(r), "inbound")]
    elif k == "expansion":
        r = agents.expansion(c["account"])
        if e["signal"] not in [s["kind"] for s in r["signals"]]:
            fails.append(f"no {e['signal']} signal")
        if e["feature"] not in [a["feature"] for a in r["asks"]]:
            fails.append(f"missing ask {e['feature']}")
        source = "rules"
    return {"id": c["id"], "title": c["title"], "kind": k, "source": source, "passed": not fails, "fails": fails}


def run_all(live=False):
    return [run_case(c, live) for c in CASES]


def main():
    live = "--live" in sys.argv
    res = run_all(live)
    if "--json" in sys.argv:
        print(json.dumps(res, indent=2))
    else:
        for r in res:
            print(f"{'PASS' if r['passed'] else 'FAIL'} {r['id']} {r['title']} ({r['source']})" + ("" if r["passed"] else f"  {r['fails']}"))
        print(f"\n{sum(r['passed'] for r in res)}/{len(res)} passed")
    sys.exit(0 if all(r["passed"] for r in res) else 1)


if __name__ == "__main__":
    main()
