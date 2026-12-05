# napkin math desk

**Every account gets the napkin math.** Know what every account could be worth, and who should talk to them next: prospects who write in, prospects who haven't yet, sign-ups in their first week, customers before they outgrow their plan. AI go-to-market agents for a usage-priced search database, on one set of routing rules. Claude reads and writes. Code prices, decides and checks every number.

A case study in go-to-market engineering for usage-priced infrastructure, using turbopuffer's public pricing as the worked example. Not affiliated with turbopuffer. Every company, person and number in the data is invented; the pricing rules follow turbopuffer's public pricing page, at illustrative rates ([docs/pricing-rules.md](docs/pricing-rules.md)).

**Live lab:** https://napkin-math-desk.replit.app

```
┌────────────┐    ┌────────────┐    ┌────────────┐    ┌────────────┐
│ claude     │───▶│ code       │───▶│ rules      │───▶│ a human    │
│ reads      │    │ prices     │    │ route      │    │ sends      │
└────────────┘    └────────────┘    └────────────┘    └────────────┘
```

## Why this shape

A search database built on object storage wins on math: what search costs today versus on object storage. So the go-to-market system should do that math for every account and show its working, the way a deployed engineer would. The model never does the arithmetic. It turns words into assumptions, each one quoted or labelled as a guess; code prices them with the published rules; routing rules decide who acts and by when; a person sends.

## What's in it

**00 The napkin.** Describe a workload in plain words ("40M support tickets, 1536-dim embeddings, 3000 namespaces, 2000 queries per second"). You get the assumptions (stated, with the quote, or inferred, or default), the monthly estimate line by line, the plan, and the one thing that drives the bill. Example: under the 1.28 GB query floor, how data is split across namespaces matters more than how much there is. Vague text gets no number, by design.

**01 Outbound.** A research agent reads each prospect's public pages with tools (`list_sources`, `read_source`, `price_workload`, `submit_findings`). Every stated value must quote its source verbatim, or it's dropped. Code decides: pursue, technical note, nurture, or hold for thin evidence. A page with instructions aimed at AI agents is flagged and ignored. Claude drafts the email; the checker rejects any number not in the facts, any vendor the facts don't name, promises, personal emails, and drafts that hide their assumptions.

**02 Inbound.** New sign-ups are read by their first week of usage, not a form. Week-one growth is projected to day 90 (damped and capped) and priced. Rockets reach a deployed engineer within 4 business hours, whatever their email domain.

**03 Expansion.** Spend trends and shared Slack channels become signals: enterprise-sized usage without a commit, a plan-gated feature asked for in a shared channel, an unused commit (it doesn't roll over), a sharp drop. Then a deal desk (commit sizing against the forecast, discount policy, approvals) and a comp comparison: paying on commits signed rewards overselling; paying on usage growth doesn't.

The rules live in [docs/playbook.md](docs/playbook.md).

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest                     # 64 tests
python -m evals.run        # 10 end-to-end evals, offline (--live for Claude)
python -m web.server       # http://localhost:8080
```

Set `ANTHROPIC_API_KEY` for Claude to do the reading, researching and writing. Without it, a rule-based parser and templates take the same paths through the same checks.

## Proof

- **64 tests**, including one per pricing rule, a check against the public calculator (1M queries on a small namespace: $1.28 queried, versus the page's $1.31 including data returned), the evidence and draft checkers, routing, SLAs, the deal desk and comp.
- **10 evals** ([evals/cases.toml](evals/cases.toml)): confident estimates, refusals, prompt injection in the workload text and in a prospect's web page, citations, enterprise plan detection, inbound tiering, expansion signals.
- CI runs both on every push.

## Honest limits

- Rates are the published caps. The rules are as published; where the page is ambiguous (the 10 KB write minimum, per request or per document), the interpretation is named.
- Data returned by queries isn't priced: its rate isn't public.
- Prospects, sign-ups and accounts are fictional. The research agent reads fixed sources, not the live web.

## What I'd do with the real thing

- **Shadow mode first.** Two weeks of agents drafting into a RevOps channel, compared against what the deployed engineers would have sent, before anything reaches a customer.
- **Calibrate on closed deals.** Re-run the napkin on every won and lost deal's real workload; tune the projection and thresholds until the estimates rank deals the way outcomes did.
- **Keep the model out of the math.** Every new number the agents use gets a tool and a test, not a prompt.
