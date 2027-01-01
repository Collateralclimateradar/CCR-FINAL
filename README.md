# Collateral Climate Radar (CCR)

**Making Climate Risk Visible Across Real Estate Collateral.**

CCR shows UAE banks which climate hazards affect the real estate that secures their loans. Its AI engine is Climate Guard AI 1.0.

| Path | Content |
| --- | --- |
| `frontend/` | The web app, in Arabic and English. It has no build step. GitHub Pages serves this folder. |
| `backend/` | The API and database migrations. See `backend/README.md`. |
| `e2e/` | Acceptance tests of the web app against the real API. |
| `index.html` | The earlier offline demo with synthetic data. It does not use the API. |

## Run the acceptance tests

They need Python with `backend/requirements-dev.txt`, Node, Playwright with Chromium, and an empty PostgreSQL database whose name ends in `_e2e`. **That database is emptied on every run.**

```bash
npm install --no-save playwright@1.63.0 axe-core@4.14.1 && npx playwright install chromium
export DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/ccr_e2e
AXE=node_modules/axe-core/axe.min.js e2e/run.sh
```

Only the climate data source and the AI model are replaced. `SCREENSHOTS=<folder>` saves an image of every page.

## Deploy

1. Run the **Apply Render Database Migrations** workflow.
2. Deploy the backend. In production, set `ENVIRONMENT=production`, `JWT_SECRET`, `MFA_ENCRYPTION_KEY` and `CORS_ALLOWED_ORIGINS`.
3. Deploy the frontend. The new pages need the new API, so keep this order.

The API address is in `frontend/index.html`, in both `ccr-api-base` and the content security policy. Change both together, also for local development.

## Before production use

- **Climate data:** check live results for all seven emirates. The tests use a controlled source.
- **Coastal map license:** Deltares publishes its maps under CDLA-Permissive-1.0. They were made with the MERIT DEM, which has its own license. Ask a lawyer to confirm the commercial use.
- **Satellite imagery:** set a licensed ArcGIS key in `frontend/index.html`, restricted to the CCR website. Without it, the map shows streets and says so.
- **Hosting:** agree with each bank and its compliance team where the data is kept before any real record is loaded. Central Bank of the UAE rules on outsourcing cover this.
- **Database:** use a paid plan with automatic backups. Keep backup files in private storage, not in this public repository.
- **Operations:** set up monitoring and an independent security test.

Flood and extreme heat levels describe a whole emirate. Coastal levels describe a map cell of about 90 m, where the coastal map has a usable value. None of them is an engineering assessment of a property or an estimate of financial loss.

## The coastal flood map

`backend/ccr/data/uae_coastal_flood.zip` is made by `backend/scripts/build_coastal_flood_map.py` from the Deltares Global Flood Maps (2021). It shows the depth of sea water in a storm expected once in 250 years, at the sea level of 2050. `about.json` inside the file holds the license and the attributions.

- The model's heights come from a survey of 2000. Land built since then, such as Palm Jumeirah, is marked as unknown. CCR keeps the ThinkHazard level of the emirate there.
- CCR also keeps the ThinkHazard level when the coordinates are in another emirate than the record says.
- Sea walls, waves and rain are not included. No free source for rain floods in the UAE was good enough.
- The limits are CCR's own: up to 0.5 m is moderate, up to 1.5 m is high, deeper is very high. Dry land next to water, and low land near the coast, is moderate.

# Offline demo

## Delete a bank after a pilot

This deletes the bank, its users, loans, tests and audit trail for good. There is no button for it in the web app.

1. Let the bank download its reports.
2. In CCR, suspend the bank on the banks page.
3. In GitHub, add the repository secret `CCR_DELETE_BANK_NAME` with the exact name of the bank. Do not type the name anywhere else: the runs of this repository are public.
4. Run **Delete A Bank** with `PREVIEW`. It counts the records and deletes nothing.
5. Run it again with `DELETE_BANK`.
6. Remove the secret.

Backups still hold the bank until they expire: 7 days for the encrypted file on GitHub. Delete copies kept anywhere else, and check how long the database plan keeps its own backups.

The rest of this file describes the demo in the root `index.html`.

## Open it

Open `index.html` in any modern browser. No server, build step, or API key is needed. The whole demo works offline.

## What is in the app

- **Executive Overview:** five headline metrics, risk distribution, assessment coverage, exposure by emirate, and three findings computed from the data.
- **Climate Risk Map:** a schematic coordinate map with one marker per collateral asset, coloured by risk, unknown, or not assessed. Click a marker to see its property card. Overlapping markers are listed for selection.
- **Collateral Portfolio:** search, emirate and risk filters, paging, a record panel with all 47 source fields, and CSV export (filtered or full).
- **Flood Scenario:** five-level rainfall slider. Exposed count, exposed value, associated loans, and change against the Moderate baseline update live.
- **Risk Analysis:** top assessed risks, a "needs attention" ranking, highest flood, heat, and loan exposure, emirate and category concentration, and data gaps.
- **CCR Intelligence:** a local rule-based assistant in English and Arabic. It answers from the live dataset and says plainly when a question is outside the data.
- **Methodology & Data:** sources, formulas, limitations, CBUAE tiers, NGFS tags, and the regulatory statement.
- **Audit Trail:** the actions performed in your session.
- **Generate Executive Report:** downloads a PNG in Arabic or English with current values. The assistant can also trigger it ("generate a report" / "اعمل لي تقرير").

Arabic is the default (right-to-left). Light and dark modes can be switched. A "Real Estate & Land Only" toggle is available.

## Data

- The app uses the 1,000 synthetic records from the supplied workbook (Main_Data). No records were generated, resampled, or changed.
- Hazard data is attributed to ThinkHazard! — World Bank GFDRR (thinkhazard.org).
- Emirate boundaries used by the server's climate screening come from Overture Maps (© OpenStreetMap contributors, Esri Community Maps contributors, Overture Maps Foundation), under the ODbL 1.0 license. See `backend/ccr/data/uae_emirates.json`.
- Source tier labels are shown for reference only. They do not match the cutoffs in the workbook's Data_Explanation sheet, and the app discloses this.

## Key rules

- Flood score = 10 × flood intensity × elevation × coast × protection, capped at 100. Heat score = 10 × extreme heat × material, capped at 100.
- Scenario exposure = scenario flood score ≥ 65. Multipliers are 0.60, 0.80, 1.00, 1.20, 1.40.
- Overall risk = 10 × composite hazard score. Demo thresholds: 35–64 Medium, 65–100 High. These are CCR demo thresholds, not regulatory thresholds.
- Implied valuation = exposure ÷ loan-to-value ratio (derived, not an appraisal).
- Expected climate loss is the source-modelled figure. It is shown separately and never added to exposed value.

## Not included

- Satellite imagery. The map is a coordinate plot.
- CSV import, record editing, and Presenter Mode.
- Marker clustering. Overlapping markers are listed on click.

All figures are synthetic. Demo environment only. Confidential — Hackathon Use.
