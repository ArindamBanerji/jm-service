# CDK experiment metric contract

The demo optimizes business outcomes: customer attendance, completed repair orders, and revenue. Action-label accuracy measures agreement with a synthetic evaluation label; it is a diagnostic reliability measure and is never a proxy for attendance or revenue.

EX-1 reports both metrics with explicit names:

- `group attendance rate`: attended appointments divided by eligible opportunities.
- `action-label accuracy`: executed action matching the evaluation label divided by scored opportunities.

The archived EX-1 comparison is intentionally separated: frozen action-label accuracy is 80.55% and learning is 57.63%, while frozen attendance is 79.25% and learning attendance is 80.97%, producing 259 additional appearances. The attendance result is the business outcome; the lower learning label accuracy is reported as a diagnostic tradeoff.

Revenue has three ledger concepts: observed revenue from completed repair orders; estimated incremental revenue from the controlled comparison; and allocated incremental revenue for accounting reconciliation. The `$9,075/month` figure is a `MODELED ILLUSTRATION`; its 95% attendance-effect envelope is approximately **−4.3 to +10.2 percentage points**, which spans zero, so it is not a validated result. All binomial intervals use Wilson score intervals, and arm differences use the conservative Newcombe difference of Wilson bounds.
