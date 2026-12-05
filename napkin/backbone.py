"""The RevOps backbone every agent writes into: owners, routing rules, SLAs, deal desk, comp.

Agents propose; these rules decide. Thresholds follow the plan minimums on the public
pricing page, so "enterprise-sized" means the same thing to the agents, the AEs and the bill."""
import json
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).resolve().parent.parent / "data"
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)  # Monday 09:00 UTC, fixed so every run agrees
TZ = {"NA": ZoneInfo("America/New_York"), "EMEA": ZoneInfo("Europe/Paris"), "APAC": ZoneInfo("Asia/Tokyo")}
ENTERPRISE_SIZED = 4096   # the enterprise plan minimum
SCALE_SIZED = 256         # the scale plan minimum


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


OWNERS = {o["id"]: o for o in load("owners")}


def ae_for(region):
    return next(o for o in OWNERS.values() if o["role"] == "AE" and o["region"] == region)


def de_for(region):
    return OWNERS["de-na"] if region == "NA" else OWNERS["de-intl"]


def due_at(start, hours, region):
    """Add business hours (Mon-Fri, 09:00-17:00) in the owner's region."""
    tz = TZ[region]
    t = start.astimezone(tz)
    left = timedelta(hours=hours)
    while True:
        day_start = t.replace(hour=9, minute=0, second=0, microsecond=0)
        day_end = t.replace(hour=17, minute=0, second=0, microsecond=0)
        if t.weekday() >= 5 or t >= day_end:
            t = (t + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
            continue
        t = max(t, day_start)
        if left <= day_end - t:
            return (t + left).astimezone(timezone.utc).isoformat()
        left -= day_end - t
        t = day_end


def route_outbound(region, confidence, bill, features, suspicious):
    """Who acts on a researched prospect, and by when. Code decides, never the model."""
    base = {"suspicious_text_ignored": suspicious}
    if confidence == "low":
        return {**base, "decision": "hold", "owners": [], "why": "Not enough evidence to estimate. No outreach until research finds the numbers."}
    if bill >= ENTERPRISE_SIZED or {"cmek", "private_networking", "byoc", "sla"} & set(features):
        ae, de = ae_for(region), de_for(region)
        return {**base, "decision": "pursue", "owners": [ae["name"], de["name"]], "due": due_at(NOW, 8, region),
                "why": f"Enterprise-sized: the estimate is at or above the ${ENTERPRISE_SIZED:,}/month enterprise minimum, or they need enterprise-only features."}
    if bill >= SCALE_SIZED:
        de = de_for(region)
        return {**base, "decision": "technical note", "owners": [de["name"]], "due": due_at(NOW, 16, region),
                "why": "Scale-sized: worth a technical note from a deployed engineer, not an AE sequence."}
    return {**base, "decision": "nurture", "owners": [], "why": "Self-serve sized. The product does the selling; no human touch."}


def route_inbound(region, projected_bill):
    if projected_bill >= ENTERPRISE_SIZED:
        de = de_for(region)
        return {"tier": "rocket", "owners": [de["name"]], "due": due_at(NOW, 4, region),
                "why": "On track to be enterprise-sized within 90 days. A deployed engineer reaches out within 4 business hours."}
    if projected_bill >= SCALE_SIZED:
        de = de_for(region)
        return {"tier": "growing", "owners": [de["name"]], "due": due_at(NOW, 16, region),
                "why": "Growing into the scale plan. An async note from a deployed engineer within 2 business days."}
    return {"tier": "hobby", "owners": [], "why": "Small and steady. Product nurture; re-scored daily."}


# ---------- deal desk ----------

DISCOUNT_POLICY = [  # illustrative policy: commit size (monthly) -> maximum discount
    (25000, 0.15), (10000, 0.10), (4096, 0.05), (0, 0.0)]
APPROVALS = [(0.15, "CEO and CFO"), (0.10, "Head of Sales"), (0.0, "RevOps (auto within policy)")]


def forecast_monthly(weekly_spend, months=12, damping=0.6):
    """Monthly spend forecast from the 8-week trend: weekly growth compounds, damped each month."""
    w = weekly_spend
    weekly_growth = (w[-1] / w[-4]) ** (1 / 3) if w[-4] > 0 else 1.0
    monthly_growth = weekly_growth ** 4.33
    level = w[-1] * 4.33
    out = []
    for _ in range(months):
        level *= 1 + (monthly_growth - 1)
        monthly_growth = 1 + (monthly_growth - 1) * damping
        out.append(round(level, 2))
    return out


def desk(weekly_spend, commit_monthly, term_months=12):
    """Price a commit: what's forecast to be stranded (no rollover), the discount policy allows, who approves."""
    fc = forecast_monthly(weekly_spend, term_months)
    stranded = sum(max(0.0, commit_monthly - m) for m in fc)
    max_disc = next(d for floor, d in DISCOUNT_POLICY if commit_monthly >= floor)
    approver = next(a for floor, a in APPROVALS if max_disc >= floor)
    current = weekly_spend[-1] * 4.33
    recommended = round(min(current, min(fc)) * 0.9 / 100) * 100
    return {"forecast": fc, "commit_monthly": commit_monthly, "stranded": round(stranded, 2),
            "stranded_share": round(stranded / (commit_monthly * term_months), 4) if commit_monthly else 0,
            "max_discount": max_disc, "approver": approver, "recommended_commit": recommended,
            "note": "Unused commit doesn't roll over, so a commit above the forecast floor strands the customer's money."}


# ---------- comp ----------

def comp(rows, rate=0.10):
    """Two plans side by side: paid on new commit value, or on realised usage growth (annualised)."""
    out = []
    for r in rows:
        on_commits = r["new_commit_monthly"] * 12 * rate
        growth = max(0, r["usage_end_monthly"] - r["usage_start_monthly"])
        on_usage = growth * 12 * rate
        stranded = max(0, r["new_commit_monthly"] - r["usage_end_monthly"]) * 12
        out.append({**r, "pay_on_commits": round(on_commits), "pay_on_usage": round(on_usage),
                    "customer_stranded_per_year": round(stranded)})
    return out
