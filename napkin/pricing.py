"""Price a search workload with turbopuffer's published pricing rules.

Every rule below cites the public pricing page (turbopuffer.com/pricing, read 2026-12-05).
The page publishes caps ("<= $0.33 per GB"), not exact unit rates, so the rates here are
the caps and are labelled illustrative everywhere they're shown. The rules themselves
(logical bytes, write minimum, batch discount, query floor and tiers, plans) are
implemented as published. Where the page is ambiguous, the interpretation is named.

Claude never calls into this module's arithmetic through text: it gets numbers back
from it as a tool. Code prices; the model reads and writes."""
import math
from dataclasses import dataclass, field

# Illustrative unit rates: the published caps.
STORAGE_PER_GB_MONTH = 0.33   # "Storage ≤ $0.33 per GB"
WRITE_PER_GB = 2.00           # "Writes ≤ $2.00 per GB"
QUERY_PER_PB = 1.00           # "Queries ≤ $1.00 per PB" of data queried

GB = 1e9
KB = 1e3
SECONDS_PER_MONTH = 30 * 24 * 3600

# "Every write is billed at least 10 KB." Interpretation: per write request (batch).
WRITE_MIN_BYTES = 10 * KB
# "the actual size of the queried namespace or 1.28 GB, whichever is greater"
QUERY_FLOOR_GB = 1.28
# "80% marginal discount" from 32 GB to 128 GB, "96% marginal discount" beyond 128 GB
QUERY_TIERS = [(32.0, 1.00), (128.0, 0.20), (math.inf, 0.04)]
# "attributes explicitly not indexed/filterable" are "billed at a 50% discount"
UNINDEXED_FACTOR = 0.5

PLANS = {  # "$16/month minimum usage", "$256/month minimum usage", ">=$4,096/month", "35% usage premium"
    "launch": {"minimum": 16, "premium": 0.0, "features": set()},
    "scale": {"minimum": 256, "premium": 0.0, "features": {"sso", "baa", "audit_logs", "ip_allowlist"}},
    "enterprise": {"minimum": 4096, "premium": 0.35,
                   "features": {"sso", "baa", "audit_logs", "ip_allowlist", "cmek", "private_networking", "byoc",
                                "single_tenancy", "sla", "support_24x7"}},
}
FEATURE_LABELS = {"sso": "SSO", "baa": "HIPAA BAA", "audit_logs": "audit logs", "ip_allowlist": "IP allowlisting",
                  "cmek": "customer-managed keys", "private_networking": "private networking", "byoc": "BYOC",
                  "single_tenancy": "single tenancy", "sla": "uptime SLA", "support_24x7": "24/7 support"}


def batch_discount(batch_kb):
    """"discount = min(0.5, max(0, 0.2 * (log10(KB) - 1)))" : not tiered, 50% from about 3.2 MB."""
    if batch_kb <= 0:
        return 0.0
    return min(0.5, max(0.0, 0.2 * (math.log10(batch_kb) - 1)))


def queried_gb(namespace_gb):
    """Billable GB for one query: the namespace size (at least 1.28 GB), with marginal discounts."""
    size = max(namespace_gb, QUERY_FLOOR_GB)
    billed, lower = 0.0, 0.0
    for upper, rate in QUERY_TIERS:
        if size <= lower:
            break
        billed += (min(size, upper) - lower) * rate
        lower = upper
    return billed


@dataclass
class Workload:
    docs: float
    dims: int = 1536
    precision: str = "f32"                 # f32 or f16
    attr_bytes: float = 1024               # indexed attribute bytes per document
    unindexed_attr_bytes: float = 0        # attributes not indexed or filterable
    namespaces: int = 1
    qps: float = 0
    rewrite_per_month: float = 1.0         # 1.0 = every document written once a month
    batch_kb: float = 1000
    features: set = field(default_factory=set)


def bytes_per_doc(w, for_writes=False):
    """Logical bytes. "Each dimension uses 4 bytes (f32)". For f16, "each dimension uses 2 bytes
    for storage and querying", but "we count f16 as 4 bytes per dimension" for writes."""
    per_dim = 4 if (w.precision == "f32" or for_writes) else 2
    return w.dims * per_dim + w.attr_bytes + w.unindexed_attr_bytes * UNINDEXED_FACTOR


def price(w):
    """Monthly estimate with every line's working, the plan, and the bill."""
    storage_gb = w.docs * bytes_per_doc(w) / GB
    write_bytes = w.docs * w.rewrite_per_month * bytes_per_doc(w, for_writes=True)
    batch_bytes = w.batch_kb * KB
    batches = write_bytes / batch_bytes if batch_bytes else 0
    billed_write_bytes = batches * max(batch_bytes, WRITE_MIN_BYTES)
    disc = batch_discount(w.batch_kb)
    ns_gb = storage_gb / max(1, w.namespaces)
    per_query_gb = queried_gb(ns_gb)
    queries = w.qps * SECONDS_PER_MONTH

    lines = [
        {"key": "storage", "label": "storage", "amount": storage_gb * STORAGE_PER_GB_MONTH,
         "working": f"{storage_gb:,.1f} GB x ${STORAGE_PER_GB_MONTH}/GB"},
        {"key": "writes", "label": "writes", "amount": billed_write_bytes / GB * WRITE_PER_GB * (1 - disc),
         "working": f"{billed_write_bytes / GB:,.1f} GB/mo x ${WRITE_PER_GB:.2f}/GB, {disc:.0%} batch discount"
                    + (" (10 KB minimum per write applied)" if batch_bytes < WRITE_MIN_BYTES else "")},
        {"key": "queries", "label": "queries", "amount": queries * per_query_gb / 1e6 * QUERY_PER_PB,
         "working": f"{queries / 1e9:,.2f}B queries/mo x {per_query_gb:,.2f} GB queried x ${QUERY_PER_PB:.2f}/PB"},
    ]
    usage = sum(x["amount"] for x in lines)
    plan = plan_for(w.features)
    p = PLANS[plan]
    premium = usage * p["premium"]
    bill = max(usage + premium, p["minimum"])
    return {
        "lines": [{**x, "amount": round(x["amount"], 2)} for x in lines],
        "usage": round(usage, 2), "plan": plan, "premium": round(premium, 2), "minimum": p["minimum"],
        "bill": round(bill, 2), "storage_gb": round(storage_gb, 2), "namespace_gb": round(ns_gb, 4),
        "per_query_gb": round(per_query_gb, 4), "queries_per_month": round(queries),
        "batch_discount": round(disc, 4), "unpriced": ["data returned by queries (flat rate per GB, not published)"],
        "insights": insights(w, ns_gb, lines, usage),
        "levers": levers(w, bill) if w.docs else [],
        "rates_note": "Illustrative rates at the published caps: $0.33/GB storage, $2.00/GB writes, $1.00/PB queried.",
    }


def levers(w, bill):
    """Changes the customer controls, each re-priced with the same rules, biggest saving first.
    f16 halves vector bytes for storage and queries (writes still count 4 bytes); bigger batches
    raise the write discount to its 50% cap."""
    from dataclasses import replace
    options = []
    if w.precision == "f32":
        options.append(("store vectors as f16 (half the bytes for storage and queries; check recall first)", replace(w, precision="f16")))
    if w.batch_kb < 3162:
        options.append(("write in batches of about 3.2 MB (the batch discount reaches its 50% cap)", replace(w, batch_kb=3200)))
    out = []
    for change, alt in options:
        new = price(alt)["bill"]
        if bill - new >= max(1, 0.01 * bill):
            out.append({"change": change, "new_monthly_estimate": new, "saves_per_month": round(bill - new, 2)})
    return sorted(out, key=lambda x: -x["saves_per_month"])


def plan_for(features):
    """The cheapest plan that includes every feature asked for."""
    for name in ("launch", "scale", "enterprise"):
        if set(features) <= PLANS[name]["features"]:
            return name
    return "enterprise"


def insights(w, ns_gb, lines, usage):
    """What a deployed engineer would point out, biggest lever first."""
    amt = {x["key"]: x["amount"] for x in lines}
    share = {k: (v / usage if usage else 0) for k, v in amt.items()}
    out = []
    if share["queries"] >= 0.3:
        if ns_gb < QUERY_FLOOR_GB:
            out.append((share["queries"], f"Each namespace is about {ns_gb * 1000:,.0f} MB, under the 1.28 GB query floor, so every "
                        f"query is billed at 1.28 GB. Queries are {share['queries']:.0%} of the bill: how the data is split drives "
                        "the cost more than how much there is."))
        elif ns_gb <= 32:
            out.append((share["queries"], f"Each query reads a whole namespace of about {ns_gb:,.1f} GB. Queries are "
                        f"{share['queries']:.0%} of the bill; splitting by tenant or category (down to the 1.28 GB floor) cuts it."))
        else:
            tier = "96%" if ns_gb > 128 else "80%"
            out.append((share["queries"], f"Queries are {share['queries']:.0%} of the bill. Each query is billed on the size of the "
                        f"namespace it searches (about {ns_gb:,.0f} GB here), with a {tier} discount on everything past "
                        f"{'128' if ns_gb > 128 else '32'} GB."))
    if share["writes"] >= 0.3:
        tip = "" if w.batch_kb < 3162 else "; writing only what changed would cut it"  # the batch lever is priced in levers()
        out.append((share["writes"], f"Writing the full corpus {w.rewrite_per_month:g} times a month makes writes "
                    f"{share['writes']:.0%} of the bill{tip}."))
    if share["storage"] >= 0.5:
        out.append((share["storage"], f"Storage is {share['storage']:.0%} of the bill: a large corpus that's rarely queried, "
                    "which is the case object storage is cheapest for."))
    out.sort(key=lambda x: -x[0])
    return [t for _, t in out] or ["Storage, writes and queries are balanced; no single rule dominates this bill."]
