# The pricing rules, and where each one comes from

Source: turbopuffer.com/pricing, read 2026-12-05. Implemented in [`napkin/pricing.py`](../napkin/pricing.py); each rule has a test in [`tests/test_pricing.py`](../tests/test_pricing.py).

| Rule | What the page says | How it's implemented |
|---|---|---|
| Logical bytes | Billed on what you ingest: "turbopuffer" is 11 logical bytes | `bytes_per_doc`: vector bytes plus attribute bytes |
| Vector size | 4 bytes per dimension (f32); f16 is 2 bytes for storage and querying, counted as 4 for writes | `bytes_per_doc(for_writes=...)` |
| Unindexed attributes | Attributes not indexed or filterable are billed at a 50% discount | `UNINDEXED_FACTOR = 0.5` |
| Write minimum | Every write is billed at least 10 KB | Applied per write request (batch). The page doesn't say per document or per request; this is the interpretation used |
| Batch discount | `min(0.5, max(0, 0.2 * (log10(KB) - 1)))`, not tiered, 50% at about 3.2 MB | `batch_discount`, tested at 10 KB, 100 KB, 1 MB, 3.2 MB |
| Query floor | Data queried is the namespace size or 1.28 GB, whichever is greater | `queried_gb` |
| Query tiers | 80% marginal discount from 32 to 128 GB, 96% beyond 128 GB | `QUERY_TIERS` |
| Plans | launch $16/month minimum, scale $256, enterprise from $4,096 with a 35% usage premium | `PLANS`, `plan_for`: the cheapest plan that has every feature asked for |
| Commitments | Unused minimums don't roll over | Used by the deal desk: commit above the forecast floor strands money |

**Rates.** The page publishes caps, not exact rates: storage at most $0.33 per GB, writes at most $2.00 per GB, queries at most $1.00 per PB queried. The code uses the caps and labels them illustrative everywhere. One check against the page's own calculator: 1M queries on a small namespace come to 1.28 PB queried, so $1.28, where the calculator shows $1.31 including data returned.

**Not priced.** Data returned by queries is billed at a flat rate per GB that isn't published. Estimates show it as unpriced rather than leaving it out silently.
