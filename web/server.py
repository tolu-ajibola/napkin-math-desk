"""The lab and its API, over the same code the tests run.

    python -m web.server          # http://localhost:8080
"""
import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from evals.run import run_all
from napkin import agents, backbone, extract, writer

STATIC = Path(__file__).parent / "static"
app = Flask(__name__, static_folder=None)

LIMITS = {"napkin": (20, 60), "write": (20, 60), "research": (4, 600), "evals": (3, 600)}
_hits = defaultdict(deque)
_lock = threading.Lock()
_cache = {}


def limited(kind):
    n, window = LIMITS[kind]
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "?").split(",")[0].strip()
    now = time.time()
    with _lock:
        q = _hits[(kind, ip)]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= n:
            return True
        q.append(now)
    return False


def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1], True
    val = fn()
    _cache[key] = (time.time(), val)
    return val, False


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:p>")
def static_files(p):
    return send_from_directory(STATIC, p)


@app.get("/robots.txt")
def robots():
    return "User-agent: *\nDisallow: /\n", 200, {"Content-Type": "text/plain"}


@app.get("/healthz")
def health():
    return {"ok": True}


@app.get("/api/state")
def api_state():
    return jsonify({
        "claude": extract.enabled(), "now": backbone.NOW.isoformat(),
        "prospects": [{"id": p["id"], "name": p["name"], "what": p["what"], "region": p["region"], "sources": len(p["sources"])}
                      for p in agents.PROSPECTS.values()],
        "inbound": [agents.inbound(s) for s in agents.SIGNUPS],
        "expansion": [agents.expansion(a) for a in agents.ACCOUNTS],
        "comp": backbone.comp(backbone.load("comp")),
        "thresholds": {"enterprise": backbone.ENTERPRISE_SIZED, "scale": backbone.SCALE_SIZED},
    })


@app.post("/api/napkin")
def api_napkin():
    if limited("napkin"):
        return jsonify({"error": "Too many runs this minute. Try again shortly."}), 429
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()[:1500]
    if not text:
        return jsonify({"error": "Describe a workload first."}), 400
    r = agents.napkin(text)
    return jsonify(r)


def _research():
    live = extract.enabled()
    return cached(("research", live), 3600, lambda: agents.research_all())


@app.post("/api/research")
def api_research():
    hit = _cache.get(("research", extract.enabled()))
    if not (hit and time.time() - hit[0] < 3600) and limited("research"):
        return jsonify({"error": "The research agent was run from here recently. Try again in a few minutes."}), 429
    rows, was_cached = _research()
    return jsonify({"results": rows, "cached": was_cached, "live": extract.enabled()})


@app.post("/api/draft")
def api_draft():
    if limited("write"):
        return jsonify({"error": "Too many drafts this minute. Try again shortly."}), 429
    body = request.get_json(silent=True) or {}
    kind, rid = body.get("kind"), body.get("id")
    if kind == "outbound":
        rows, _ = _research()
        r = next((x for x in rows if x["id"] == rid), None)
        if not r or not r["price"]:
            abort(404)
        facts, tpl = agents.outbound_facts(r), agents.outbound_template
    elif kind == "napkin":
        r = agents.napkin(((body.get("text") or "").strip())[:1500])
        if not r["price"]:
            return jsonify({"error": r.get("refusal", "Not enough to estimate.")}), 400
        r.update(name="your team", what="", region="NA")
        facts = agents.outbound_facts({"name": "your team", "what": "your product", "assumptions": r["assumptions"], "price": r["price"]})
        kind, tpl = "outbound", agents.outbound_template
    elif kind == "inbound" and rid in agents.SIGNUPS:
        facts, tpl = agents.inbound_facts(agents.inbound(rid)), agents.inbound_template
    elif kind == "expansion" and rid in agents.ACCOUNTS:
        facts, tpl = agents.expansion_facts(agents.expansion(rid)), agents.expansion_template
    else:
        abort(400)
    return jsonify({**writer.write(kind, facts, tpl), "facts": facts})


@app.post("/api/desk")
def api_desk():
    body = request.get_json(silent=True) or {}
    acct = agents.ACCOUNTS.get(body.get("account"))
    try:
        commit = max(0.0, min(200000.0, float(body.get("commit", 0))))
    except (TypeError, ValueError):
        abort(400)
    if not acct:
        abort(404)
    return jsonify(backbone.desk(acct["weekly_spend"], commit))


@app.post("/api/evals")
def api_evals():
    live = extract.enabled()
    hit = _cache.get(("evals", live))
    if hit and time.time() - hit[0] < 600:
        return jsonify({"live": live, "cached": True, "results": hit[1]})
    if limited("evals"):
        return jsonify({"error": "The evals were run from here recently. Try again in a few minutes."}), 429
    res = run_all(live=live)
    _cache[("evals", live)] = (time.time(), res)
    return jsonify({"live": live, "cached": False, "results": res})


@app.after_request
def headers(resp):
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), threaded=True)
