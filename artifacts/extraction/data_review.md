# Phase 2 synthetic-data review

Five examples per domain were inspected for formulaic language, exact repeated values, unrealistic evidence density, and edge-case coverage.
The requested counts sum to 50 rather than 60, so the remaining ten examples per domain are assigned medium difficulty.

## insurance

- `insurance-00` (easy): 45-year-old male presenting for annual wellness exam. No complaints. Blood pressure 118/76, HR 72, BMI 24. Non-smoker, no chronic conditions, up to date on vaccinations.
- `insurance-01` (easy): 32-year-old female requesting refill of oral contraceptive prescription. Last pelvic exam 11 months ago, normal. No new symptoms, no smoking history, BP 112/70.
- `insurance-02` (easy): 67-year-old female with well-controlled type 2 diabetes requesting quarterly lab work including HbA1c, CMP, and lipid panel. Last HbA1c was 6.8%, on metformin only.
- `insurance-03` (easy): 28-year-old male with mild intermittent asthma requesting refill of albuterol inhaler. Uses inhaler fewer than 2 times per week, no nocturnal symptoms, no ER visits in past year.
- `insurance-04` (easy): 55-year-old male with hypertension, well-controlled on lisinopril 10mg. Requesting routine follow-up visit. BP today 128/82, HR 68. No headache, no vision changes.
- Review status: retained for Phase 2. Hard and edge cases require manual review before production use.

## procurement

- `procurement-00` (easy): Reorder of standard office supplies from an approved vendor with a blanket purchase order already in place.
- `procurement-01` (easy): Monthly replenishment of janitorial consumables from a long-standing supplier under an active master service agreement.
- `procurement-02` (easy): Purchase of printer cartridges from a catalog supplier listed on the preferred vendor list.
- `procurement-03` (easy): Renewal of a software license for an internal productivity tool with the same vendor and unchanged terms.
- `procurement-04` (easy): Order for safety gloves and protective eyewear from a certified PPE supplier under an existing framework agreement.
- Review status: retained for Phase 2. Hard and edge cases require manual review before production use.

## trading

- `trading-00` (easy): AAPL call options expiring in 30 days, strong earnings beat reported this morning, IV relatively low, sector momentum positive
- `trading-01` (easy): SPY put spread, broad market showing overbought RSI at 78, Fed meeting next week, position sizing within normal limits
- `trading-02` (easy): MSFT long equity, cloud revenue growth accelerating, PE ratio in line with peers, no major near-term catalysts
- `trading-03` (easy): GLD long position, inflation data came in hot, real yields declining, dollar weakening trend intact
- `trading-04` (easy): TSLA short via puts, valuation stretched at 80x forward earnings, delivery numbers missed consensus by 12%
- Review status: retained for Phase 2. Hard and edge cases require manual review before production use.
