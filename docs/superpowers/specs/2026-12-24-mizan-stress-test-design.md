# Mizan (ميزان): climate stress test of real estate collateral

**Why.** The Central Bank of the UAE gives banks a fall in property value per hazard, flood zone and property type, and requires a yearly, documented scenario analysis (Regulation C 8/2025, 4.11). Mizan applies those rates to a bank's own collateral and loans and shows, in dirhams, what is no longer covered.

**Approaches considered.** (1) Compute from the existing loan and collateral registers: needs loan origination dates that banks' collateral files do not hold. (2) A self-contained test from two files, saved with its inputs: chosen. (3) Own flood depth model: needs paid building-level data; can later supply the zones.

**Inputs.** A collateral file (reference, property type, value and date, loan amount, loan reference, currency, emirate, coordinates, storm surge zone, rainfall zone) and a rates file (hazard, zone, property type, central rate, optional low and high rate). A demo set is built in and always labelled as demo.

**Rules**
- Decimal arithmetic. Each loss is rounded once, to the fils. Totals are sums of the lines.
- A loan on several properties counts once: its full balance is repeated on each row, and coverage is judged for the loan as a whole.
- Nothing is guessed. A row that lacks something is left out, with its reasons, and the coverage of the result is shown. If one property of a loan is left out, the whole loan is.
- A separate implementation (integer fils) checks every line and total. On any difference there is no result.
- Every saved test keeps its inputs, rates, method version and fingerprints, and the database refuses to change it.
- Warnings never change a number: old valuation, doubtful location, loan above value, value derived from a loan-to-value ratio.

**Limits.** No probability of default, provisions or capital effect. The accuracy of a forecast is that of the bank's rates and data. AED only. A property with several loans is left out.

**Not now.** Free-text questions for Climate Guard AI, mitigation measures, building-level flood maps.
