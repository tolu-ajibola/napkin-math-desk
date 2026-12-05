"""The API end to end, through Flask's test client."""
from web.server import app


def test_api():
    c = app.test_client()
    s = c.get("/api/state").get_json()
    assert len(s["prospects"]) == 7 and len(s["inbound"]) == 6 and len(s["expansion"]) == 5
    n = c.post("/api/napkin", json={"text": "40M docs, 1536 dims, 3000 namespaces, 2000 qps"}).get_json()
    assert n["price"]["bill"] > 0
    assert c.post("/api/napkin", json={"text": ""}).status_code == 400
    r = c.post("/api/research", json={}).get_json()
    assert len(r["results"]) == 7
    d = c.post("/api/draft", json={"kind": "outbound", "id": "lexalith"}).get_json()
    assert d["rejected"] == []
    assert c.post("/api/draft", json={"kind": "outbound", "id": "vantor"}).status_code == 404
    assert c.post("/api/draft", json={"kind": "nope"}).status_code == 400
    k = c.post("/api/desk", json={"account": "halden", "commit": 9000}).get_json()
    assert "stranded" in k
    assert c.get("/robots.txt").data.startswith(b"User-agent")


def test_research_one_prospect_at_a_time():
    c = app.test_client()
    r = c.post("/api/research", json={"id": "lexalith"}).get_json()
    assert r["result"]["id"] == "lexalith" and r["result"]["price"]
    assert c.post("/api/research", json={"id": "nobody"}).status_code == 404
