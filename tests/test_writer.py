"""Claude writes, code checks: invented numbers, unnamed vendors, promises and hidden assumptions are rejected."""
from types import SimpleNamespace as NS

from napkin import agents, writer


def facts():
    return agents.outbound_facts(agents.research("lexalith", use_claude=False))


def draft(body):
    return NS(content=[NS(type="tool_use", id="t", name="submit_draft", input={"subject": "s", "body": body})])


class Fake:
    def __init__(self, turns):
        self.turns, self.sent = list(turns), []
        self.messages = NS(create=self.create)

    def create(self, **kw):
        self.sent.append(kw)
        return self.turns.pop(0)


def test_checker_rules():
    f = facts()
    p = " ".join(writer.check({"body": "You'd pay $1,234 a month, we guarantee it, unlike Pinecone. mail me at a@gmail.com"}, f, "outbound"))
    assert "1,234" in p and "pinecone" in p.lower() and "promises" in p and "personal email" in p and "assumptions" in p


def test_template_passes_its_own_checker():
    d = writer.write("outbound", facts(), agents.outbound_template, use_claude=False)
    assert d["rejected"] == [] and "assum" in d["body"]


def test_bad_draft_gets_one_retry_with_reasons():
    good = f"Napkin math: about ${facts()['monthly_estimate']:,.0f}/month, built on assumptions. What do you pay today?"
    c = Fake([draft("About $999,999/month, guaranteed."), draft(good)])
    d = writer.write("outbound", facts(), agents.outbound_template, use_claude=True, client=c)
    assert d["source"] == "claude" and len(d["rejected"]) == 1
    assert "rejected by the checker" in c.sent[1]["messages"][0]["content"]


def test_two_bad_drafts_fall_back_to_the_template():
    c = Fake([draft("About $999,999/month."), draft("About $999,999/month.")])
    d = writer.write("outbound", facts(), agents.outbound_template, use_claude=True, client=c)
    assert d["source"] == "template" and len(d["rejected"]) == 2


def test_vendor_named_in_the_facts_is_allowed():
    f = {**facts(), "current_vendor": "pgvector"}
    assert not [p for p in writer.check({"body": "Moving off pgvector, based on assumptions."}, f, "outbound") if "pgvector" in p]


def test_offline_evals_pass():
    from evals.run import run_all
    assert all(r["passed"] for r in run_all(live=False))


def test_enterprise_premium_is_not_mistaken_for_the_plan_minimum():
    # Lexalith: usage + 35% premium is above the $4,096 minimum, so the email must not say "the bill is the minimum"
    d = writer.write("outbound", facts(), agents.outbound_template, use_claude=False)
    assert "plan minimum" not in d["body"] and "$6,358" in d["body"]


def test_dashes_and_placeholders_are_sent_back():
    p = " ".join(writer.check({"body": "Queries dominate—though batching helps. Assumptions apply. — [Name]"}, facts(), "outbound"))
    assert "dash" in p and "placeholder" in p


def test_enterprise_sized_estimate_copies_the_ae_and_names_no_self_serve_plan():
    r = agents.napkin("500M product vectors, 768-dim, in a single namespace, 300 queries per second, refreshed daily", use_claude=False)
    f = agents.outbound_facts({"name": "your team", "what": "your product", "region": "NA", "assumptions": r["assumptions"], "price": r["price"]})
    assert f["deal_size"].startswith("enterprise") and f["cc"] == "Priya Raman" and f["from"] == "Sam Whitaker"
    d = writer.write("outbound", f, agents.outbound_template, use_claude=False)
    assert d["rejected"] == [] and "launch plan" not in d["body"].lower() and "Priya Raman" in d["body"] and d["body"].endswith("Sam")


def test_a_figure_with_the_cents_dropped_is_not_invented():
    f = {"amount": 99532.8}
    assert writer.check({"body": "Queries: $99,532 and $99,533. Assumptions apply."}, f, "outbound") == []
    assert writer.check({"body": "Queries: $99,540. Assumptions apply."}, f, "outbound")
