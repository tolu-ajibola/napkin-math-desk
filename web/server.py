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

LIMITS = {"napkin": (20, 60), "write": (20, 60), "research": (4, 600), "research_one": (28, 600), "evals": (3, 600)}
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


def _research_one(pid):
    return cached(("research", pid, extract.enabled()), 3600, lambda: agents.research(pid))


def _research():
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as ex:
        got = list(ex.map(_research_one, agents.PROSPECTS))
    return [r for r, _ in got], all(c for _, c in got)


def _is_cached(pid):
    hit = _cache.get(("research", pid, extract.enabled()))
    return bool(hit and time.time() - hit[0] < 3600)


@app.post("/api/research")
def api_research():
    """With an id: one prospect, so the page can show each as it lands. Without: all seven."""
    pid = (request.get_json(silent=True) or {}).get("id")
    if pid is not None:
        if pid not in agents.PROSPECTS:
            abort(404)
        if not _is_cached(pid) and limited("research_one"):
            return jsonify({"error": "The research agent was run from here recently. Try again in a few minutes."}), 429
        row, was_cached = _research_one(pid)
        return jsonify({"result": row, "cached": was_cached, "live": extract.enabled()})
    if not all(_is_cached(p) for p in agents.PROSPECTS) and limited("research"):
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
        r = _research_one(rid)[0] if rid in agents.PROSPECTS else None
        if not r or not r["price"]:
            abort(404)
        facts, tpl = agents.outbound_facts(r), agents.outbound_template
    elif kind == "napkin":
        r = agents.napkin(((body.get("text") or "").strip())[:1500])
        if not r["price"]:
            return jsonify({"error": r.get("refusal", "Not enough to estimate.")}), 400
        facts = agents.outbound_facts({"name": "your team", "what": "your product", "region": "NA",
                                       "assumptions": r["assumptions"], "price": r["price"]})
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
