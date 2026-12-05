"""Routing rules, business-hour SLAs, deal desk policy and comp."""
from napkin import backbone as B


def test_sla_counts_business_hours_in_the_owner_region():
    # Monday 09:00 UTC is 04:00 in New York: the clock starts at 09:00 there, 4 hours -> 13:00 = 18:00 UTC
    assert B.due_at(B.NOW, 4, "NA") == "2026-11-30T18:00:00+00:00"
    # Monday 09:00 UTC is 18:00 in Tokyo, after hours: starts Tuesday 09:00 JST = Tuesday 00:00 UTC
    assert B.due_at(B.NOW, 4, "APAC") == "2026-12-01T04:00:00+00:00"


def test_outbound_routing_thresholds_follow_the_plan_minimums():
    assert B.route_outbound("NA", "high", 5000, [], False)["decision"] == "pursue"
    assert B.route_outbound("NA", "high", 1000, [], False)["decision"] == "technical note"
    assert B.route_outbound("NA", "high", 100, [], False)["decision"] == "nurture"
    assert B.route_outbound("NA", "high", 100, ["cmek"], False)["decision"] == "pursue"
    assert B.route_outbound("NA", "low", 99999, [], False)["decision"] == "hold"


def test_desk_flags_stranded_commit_and_escalates_big_discounts():
    flat = [1000] * 8
    over = B.desk(flat, 10000)
    assert over["stranded"] > 0 and over["max_discount"] == 0.10 and over["approver"] == "Head of Sales"
    assert B.desk(flat, 30000)["approver"] == "CEO and CFO"
    assert B.desk(flat, 3000)["approver"].startswith("RevOps")


def test_recommended_commit_never_exceeds_current_spend():
    w = [1000, 1100, 1200, 1300, 1400, 1500, 1600, 1700]
    assert B.desk(w, 0)["recommended_commit"] <= 1700 * 4.33


def test_comp_on_usage_growth_rewards_the_right_sized_deal():
    a, b = B.comp(B.load("comp"))
    assert a["pay_on_commits"] > b["pay_on_commits"]
    assert b["pay_on_usage"] > a["pay_on_usage"]
    assert a["customer_stranded_per_year"] > 0 and b["customer_stranded_per_year"] == 0
