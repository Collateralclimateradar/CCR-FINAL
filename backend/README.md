Climate Guard AI — Backend

Backend services for Climate Guard AI, a banking climate-risk platform focused on real-estate collateral.

Product tagline: Making Climate Risk Visible Across Real Estate Collateral.

Current status: Active development. The backend serves the CCR web app in frontend/. See the repository README for the state of the whole platform and what still blocks production use.

1. Current capabilities

Identity and access

* User login using email and password.
* JWT access tokens, ended at once when a password, role or account status changes.
* Login throttling: 10 failed attempts per email in 15 minutes.
* User management by bank administrators, with one-time temporary passwords.
* Bank onboarding by CCR platform administrators, who cannot read bank portfolios.
* Authenticated current-user endpoint.
* Organization-scoped data access.
* Role-based authorization for protected operations.
* Development-only organization routes are disabled by default and are never enabled in production.

Banking collateral data

* Organization and user models.
* Collateral creation, retrieval, update, archive, and restore.
* Organization-level collateral isolation.
* CSV and Excel collateral import with a preview. Existing references, swapped coordinates and coordinates outside the country are reported.
* Property valuation records.
* Loan register and loan-to-collateral allocations. Row locks keep the total within the outstanding balance, and an integrity report checks existing data.
* Edits based on an outdated record are refused with 409.
* Audit events for supported operations.

Climate data and geographic screening

* Climate location screening for collateral with valid coordinates.
* ThinkHazard provider integration.
* UAE administrative-area resolution.
* Coordinates outside the UAE: the emirate written in the record is screened instead. The saved results carry the administrative level `stated_admin1`, and reports, exports and the web app mark the location for review. Without a known emirate, the screening fails with a reason. Coordinates inside the UAE always decide, and a different written emirate is reported.
* Screening for:
    * Flood
    * Coastal hazards
    * Extreme heat
* Stored screening results include provider, source, retrieval time, coordinates, hazard classification, and assessment scope.
* Screening history and current screening status endpoints.
* Lifecycle checks for collateral location changes.
* Portfolio screening runs that survive outages and restarts, record a reason for every collateral that was not screened, and can be continued, retried or cancelled.
* Optional AI explanation of a saved screening. It never changes a classification.

Important limitation: Geographic screening is not a property-level engineering assessment. Administrative-area hazard classifications do not establish the exact risk to an individual building, its vulnerability, or its expected financial loss.

Climate exposure reporting

* Authenticated, organization-scoped collateral climate exposure report.
* Reporting can connect available collateral, climate screening, loan, and allocation information.
* Concentration by region, city or property type, within each currency.
* CSV and Excel export, recorded in the audit log.
* The report endpoint is read-only and does not trigger new provider requests or modify records.

2. Important API areas

All version 1 endpoints use the /api/v1 prefix.

Area	Purpose
/health	Application and database health
/auth	Login, current user and password change
/platform-admin/organizations	Bank onboarding (platform administrators)

Below /organizations/{organization_id}:

/users	User management (bank administrators)
/collaterals	Collateral, import, valuations, screening and AI explanation
/loans	Loan register and /loans/{loan_id}/collateral-allocations
/loan-collateral-integrity	Integrity report
/climate-screening-runs	Portfolio screening
/climate-screening-policy	Screening age limit
/collateral-climate-exposure	Exposure report, /concentration and /export
/audit-logs	Audit log

For exact request and response schemas, use the API source code and the interactive API documentation in a non-production environment.

3. Climate assessment limitations

Climate Guard AI must distinguish between:

1. Hazard screening: Geographic classification from an external climate-data provider.
2. Property vulnerability: The physical characteristics and resilience of an individual property.
3. Financial impact: Potential effects on collateral value, loan exposure, and bank losses.

These are different analytical stages.

The current geographic screening implementation does not itself calculate property-level vulnerability, calibrated probabilities of damage, expected credit loss, or financial loss.

Any provisional risk scores or classifications must be clearly identified as provisional and must not be presented as calibrated probabilities or financial-loss estimates.

ThinkHazard classifications must retain their source, date, geographic scope, and limitations.

4. Security and environment

* Authentication configuration requires a secure JWT secret.
* Protected operations require an authenticated user.
* Organization authorization must be enforced for organization-owned data.
* Development routes without authentication are disabled by default.
* Development routes must never be enabled in production.
* Interactive API documentation is disabled in production.
* Use strong database credentials and keep secrets outside source control.

Do not expose development configuration or test credentials to the public internet.

5. Run locally with Docker

1. Copy .env.example to .env.
2. Set a strong database password and matching database connection URL.
3. Configure the required authentication settings, including a secure JWT secret.
4. From the backend/ directory, run:

docker compose up --build

5. Check the health endpoint:

http://localhost:8000/api/v1/health

Interactive API documentation is available in non-production environments:

http://localhost:8000/docs

6. Run tests

Install development dependencies:

pip install -r requirements-dev.txt

Run the backend test suite. It uses SQLite, and needs no database server:

pytest

The locking and concurrency tests need PostgreSQL:

DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/ccr_test pytest tests/*_postgres.py

The acceptance tests are described in the repository README.

GitHub Actions runs the configured backend tests. A successful test run confirms that the executed tests passed; it does not by itself establish production readiness or regulatory compliance.

Back up the database

The Back Up Render Database workflow makes an encrypted backup, restores it into a temporary database and tries the pending migrations there. It needs the repository secret CCR_BACKUP_PASSPHRASE, with at least 20 characters. Run it before every migration and download the file from the workflow run within 7 days. To restore it:

gpg --decrypt ccr-database.dump.gpg | pg_restore --dbname="$DATABASE_URL" --clean --if-exists --no-owner --no-acl

7. Backend structure

backend/
  ccr/
    api/
      v1/             Versioned API routes
    core/             Configuration, security, and logging
    db/               Database connection and base models
    models/           Database models
    schemas/          Request and response schemas
    services/         Business logic and provider integrations
  migrations/         Alembic database migrations
  tests/              Automated backend tests

8. Development roadmap

The following areas still require implementation, validation, or production hardening:

* Validate climate-data coverage and reliability across all seven UAE emirates.
* Document provider limitations, geographic resolution, and data freshness.
* Develop and validate a defensible climate-risk methodology.
* Develop a separately validated methodology for financial impact.
* Set up monitoring, backups and an independent security test.
* Update deployment and bank-integration documentation.

9. Data and regulatory principles

* Synthetic data must always be clearly labeled as synthetic.
* Collateral value, loan exposure, and financial loss are different measures.
* Do not invent missing climate data or imply unsupported geographic precision.
* Do not claim regulatory approval or compliance without a documented verification process against official requirements.
* Preserve source attribution, retrieval dates, assessment scope, and data limitations.

Climate Guard AI is under active development. This repository does not represent a certified banking risk system or a production deployment.
