Climate Guard AI — Backend

Backend services for Climate Guard AI, a banking climate-risk platform focused on real-estate collateral.

Product tagline: Making Climate Risk Visible Across Real Estate Collateral.

Current status: Active development. The backend contains core banking data models, authentication, organization-scoped access, collateral and loan workflows, geographic climate screening, and exposure reporting. It is not yet a production-ready banking system.

1. Current capabilities

Identity and access

* User login using email and password.
* JWT access tokens.
* Authenticated current-user endpoint.
* Organization-scoped data access.
* Role-based authorization for protected operations.
* Development-only organization routes are disabled by default and are never enabled in production.

Banking collateral data

* Organization and user models.
* Collateral creation, retrieval, update, archive, and restore.
* Organization-level collateral isolation.
* CSV collateral import preview and execution.
* Property valuation records.
* Loan and collateral allocation workflows.
* Audit events for supported operations.

Climate data and geographic screening

* Climate location screening for collateral with valid coordinates.
* ThinkHazard provider integration.
* UAE administrative-area resolution.
* Screening for:
    * Flood
    * Coastal hazards
    * Extreme heat
* Stored screening results include provider, source, retrieval time, coordinates, hazard classification, and assessment scope.
* Screening history and current screening status endpoints.
* Lifecycle checks for collateral location changes.

Important limitation: Geographic screening is not a property-level engineering assessment. Administrative-area hazard classifications do not establish the exact risk to an individual building, its vulnerability, or its expected financial loss.

Climate exposure reporting

* Authenticated, organization-scoped collateral climate exposure report.
* Reporting can connect available collateral, climate screening, loan, and allocation information.
* The report endpoint is read-only and does not trigger new provider requests or modify records.

2. Important API areas

All version 1 endpoints use the /api/v1 prefix.

Area	Purpose
/health	Application and database health
/auth	Login and current-user information
/collaterals	Collateral operations
/organizations/{organization_id}/collaterals	Organization-scoped collateral climate screening
/organizations/{organization_id}/collateral-climate-exposure	Collateral climate exposure report
/audit	Audit event access
/loan-collateral-allocations	Loan and collateral allocation workflows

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

Run the backend test suite:

pytest

GitHub Actions runs the configured backend tests. A successful test run confirms that the executed tests passed; it does not by itself establish production readiness or regulatory compliance.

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
* Connect the frontend to authenticated backend APIs.
* Complete end-to-end integration testing.
* Strengthen production security, monitoring, backups, and operational controls.
* Update deployment and bank-integration documentation.

9. Data and regulatory principles

* Synthetic data must always be clearly labeled as synthetic.
* Collateral value, loan exposure, and financial loss are different measures.
* Do not invent missing climate data or imply unsupported geographic precision.
* Do not claim regulatory approval or compliance without a documented verification process against official requirements.
* Preserve source attribution, retrieval dates, assessment scope, and data limitations.

Climate Guard AI is under active development. This repository does not represent a certified banking risk system or a production deployment.
