# Lead scoring rubric (initial policy)

| Signal | Weight | Evidence examples |
|---|---:|---|
| Clear in-scope need | +2 | Website, app, CRM integration, AI workflow, automation |
| Budget stated | +2 | Explicit range/value, not an inferred amount |
| Near-term timeline | +2 | ASAP, within weeks, this month |
| Longer/unspecified timeline | +1 | Next quarter, later this year |
| Confirmed decision-maker | +2 | Founder, owner, CTO, CEO, director |
| Company identified | +1 | Explicit organisation name |
| Organisational buying context | +1 | “our team”, “we need” |
| Explicit non-buying / out-of-scope intent | -3 | Student-only, free assignment, just browsing, spam |

Initial bands: Hot >= 6; Warm 3–5; Cold < 3. These are starting thresholds for the deterministic mock baseline, not universal truth. Sensitive, opt-out, injection and low-confidence cases are intercepted or handed over by code regardless of score. When a Cold classification has confidence below 0.75, route to a human to protect Hot-lead recall.

For incomplete enquiries, a directly stated in-scope need or explicit engagement may justify a tentative Warm classification even when its point total is below the Warm band. This never promotes a lead to Hot. Sparse evidence remains low-confidence and is routed to a human. Explicit non-buying or out-of-scope intent takes precedence over keyword matches, so a negated service mention is not treated as buying intent.

The offline heuristic recognizes a small English/typo lexicon (including invoice-processing automation and common website misspellings). These patterns are a deterministic evaluation aid, not production multilingual understanding; unsupported languages and unseen phrasing should be reviewed by a human.

A live model's rubric adherence must be measured against the labelled evaluation set; do not tune thresholds on the final test set without documenting the change.
