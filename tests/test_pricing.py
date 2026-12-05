"""Each published pricing rule, tested on its own."""
import math

import pytest

from napkin import pricing as P


def test_query_floor_matches_the_public_calculator():
    # 1M queries on a tiny namespace are billed at 1.28 GB each: 1.28 PB -> $1.28.
    # The pricing page's calculator shows $1.31, the difference being data returned (not published, not priced here).
    assert 1e6 * P.queried_gb(0.003) / 1e6 * P.QUERY_PER_PB == pytest.approx(1.28)


@pytest.mark.parametrize("ns_gb,billed", [(0.1, 1.28), (1.28, 1.28), (10, 10), (32, 32), (128, 32 + 96 * 0.2),
                                          (500, 32 + 96 * 0.2 + 372 * 0.04)])
def test_query_tiers(ns_gb, billed):
    assert P.queried_gb(ns_gb) == pytest.approx(billed)


@pytest.mark.parametrize("kb,disc", [(1, 0.0), (10, 0.0), (100, 0.2), (1000, 0.4), (3162.28, 0.5), (100000, 0.5)])
def test_batch_discount_formula(kb, disc):
    assert P.batch_discount(kb) == pytest.approx(disc, abs=1e-4)


def test_batch_discount_is_continuous_not_tiered():
    assert 0.2 < P.batch_discount(200) < P.batch_discount(300) < 0.4


def test_small_writes_are_billed_at_10kb_each():
    w = P.Workload(docs=1000, dims=8, attr_bytes=0, batch_kb=1)  # 32-byte docs in 1 KB batches
    p = P.price(w)
    writes = next(l for l in p["lines"] if l["key"] == "writes")
    assert "10 KB minimum" in writes["working"]
    # 32 KB of data in 32 batches, each billed as 10 KB = 320 KB
    assert writes["amount"] == pytest.approx(320e3 / 1e9 * 2.0, abs=0.01)


def test_f16_halves_storage_but_not_writes():
    f32 = P.Workload(docs=1e6, dims=1024, attr_bytes=0, precision="f32")
    f16 = P.Workload(docs=1e6, dims=1024, attr_bytes=0, precision="f16")
    assert P.bytes_per_doc(f16) == P.bytes_per_doc(f32) / 2
    assert P.bytes_per_doc(f16, for_writes=True) == P.bytes_per_doc(f32, for_writes=True)


def test_unindexed_attributes_are_half_price():
    a = P.Workload(docs=1, dims=0, attr_bytes=0, unindexed_attr_bytes=1000)
    assert P.bytes_per_doc(a) == 500


def test_logical_bytes_example_from_the_page():
    # "if you insert 'turbopuffer' you'd be billed for 11 logical bytes"
    w = P.Workload(docs=1, dims=0, attr_bytes=len("turbopuffer"))
    assert P.bytes_per_doc(w) == 11


@pytest.mark.parametrize("features,plan", [(set(), "launch"), ({"sso"}, "scale"), ({"baa"}, "scale"),
                                           ({"cmek"}, "enterprise"), ({"sso", "private_networking"}, "enterprise")])
def test_cheapest_plan_with_the_features(features, plan):
    assert P.plan_for(features) == plan


def test_minimum_applies_and_enterprise_premium_is_35_percent():
    small = P.price(P.Workload(docs=1000, dims=128))
    assert small["bill"] == 16 and small["plan"] == "launch"
    ent = P.price(P.Workload(docs=500e6, dims=1024, namespaces=100, qps=500, features={"cmek"}))
    assert ent["premium"] == pytest.approx(ent["usage"] * 0.35, rel=1e-6)
    assert ent["bill"] == pytest.approx(max(ent["usage"] * 1.35, 4096), rel=1e-6)


def test_bill_never_decreases_with_more_usage():
    base = dict(docs=10e6, dims=768, namespaces=10, qps=50)
    b = P.price(P.Workload(**base))["bill"]
    for k, v in (("docs", 20e6), ("qps", 100), ("dims", 1536)):
        assert P.price(P.Workload(**{**base, k: v}))["bill"] >= b


def test_tenancy_insight_when_namespaces_are_under_the_floor():
    p = P.price(P.Workload(docs=40e6, dims=1536, namespaces=3000, qps=2000))
    assert "1.28 GB query floor" in p["insights"][0]


def test_levers_are_repriced_with_the_same_rules():
    w = P.Workload(docs=500e6, dims=768, namespaces=1, qps=300, rewrite_per_month=30)
    p = P.price(w)
    lv = {x["change"].split(" (")[0]: x for x in p["levers"]}
    assert set(lv) == {"store vectors as f16", "write in batches of about 3.2 MB"}
    f16 = P.price(P.Workload(docs=500e6, dims=768, namespaces=1, qps=300, rewrite_per_month=30, precision="f16"))
    assert lv["store vectors as f16"]["new_monthly_estimate"] == f16["bill"]
    assert p["levers"][0]["saves_per_month"] >= p["levers"][1]["saves_per_month"]
