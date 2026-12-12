# PaySplit: Beginner Handover for a Tutor

Use this document to teach me this project from the beginning. I am a beginner. Explain one idea at a time, define unfamiliar words, show where the code lives, ask me short questions, and wait for my answer before moving on. Do not assume that I already understand APIs, Python, databases, payments, or deployment.

## What the project is

PaySplit is a backend API for splitting a user's incoming salary into savings wallets and payments to beneficiaries according to rules the user creates. There is no finished frontend in this project; Swagger is the interactive API explorer used to try the backend.

The deployed API is `https://paysplit-0eec.onrender.com`. Its health check is `/health`, and its Swagger documentation is `/docs`.

## The important idea: how a request moves through the code

```text
Browser, mobile app, or Swagger
        |
        | HTTP request, sometimes with a Supabase access token
        v
app/main.py -> app/api/v1/endpoints.py
        |              |
        |              +--> app/schemas/ checks request fields
        |              +--> app/integrations/ calls HePaid, Paystack, or Ninja
        |              +--> app/services/ performs business operations
        |              +--> app/models/ and app/db/ read/write PostgreSQL
        v
JSON response (or a payment checkout URL)
```

An API route is a URL plus an HTTP action. For example, `POST /api/v1/wallets` asks the server to create a wallet. `GET /api/v1/wallets` asks it to list wallets. Most account-specific routes require `Authorization: Bearer <access token>` from Supabase login.

## Main folders and files

| Path | What it does |
| --- | --- |
| `app/main.py` | Creates the FastAPI application, installs CORS settings, attaches all `/api/v1` routes, and defines `/` and `/health`. |
| `app/api/v1/endpoints.py` | The main route/controller file. It receives HTTP requests, checks authentication, calls provider integrations and services, and returns responses. |
| `app/schemas/` | Pydantic request/response shapes. They validate incoming data, such as wallet names, split amounts, and the Ninja KYC request. |
| `app/models/` | SQLAlchemy descriptions of database tables: users' wallets, beneficiaries, rules, transactions, ledger records, and KYC profiles. |
| `app/db/database.py` | Reads the database URL, opens PostgreSQL connections, and provides a database session to routes. |
| `app/db/base.py` | Base setup shared by database models. |
| `app/core/config.py` | Loads environment settings from `.env` locally or Render environment variables when deployed. |
| `app/core/encryption.py` | Encrypts sensitive bank-account data before storing it. |
| `app/integrations/` | Code that speaks to external providers. `supabase_auth.py` handles Supabase Auth; `hepaid.py` handles HePaid test checkout and verification; `paystack.py` handles Paystack test payments/webhooks; `ninja.py` handles Ninja sandbox identity checks and optional hosted KYC webhook signing; `dojah.py` contains the optional Dojah webhook helper; `email.py` is email-provider support. |
| `app/services/split_engine.py` | Calculates rule allocations and posts paired debit/credit records to the ledger. It also updates savings-wallet balances. |
| `app/services/transaction_service.py` | Records a provider-confirmed salary deposit in the ledger. |
| `app/services/paystack_service.py` | Handles Paystack payout setup and payout settlement. |
| `app/tasks/scheduler.py` | Runs a salary split cycle once, checks KYC payout limits, and dispatches beneficiary payouts. The current trigger is a confirmed salary event/verification, not a continuously running calendar job. |
| `create_tables.py` | Creates or updates the project's PostgreSQL tables when run locally or during Render startup. |
| `requirements.txt` | Lists Python packages the app needs. |
| `.env.example` | A template showing environment-variable names. It contains placeholders, not the real credentials. Never upload or share `.env`. |
| `render.yaml` | Render deployment configuration: Python build/start commands, health-check route, and environment-variable names. |
| `README.md` | Setup instructions, route/provider notes, and the required tool-choice writeup. |
| `DEMO_SCRIPT.md` | Suggested order and narration for the required short project demo. |
| `tests/` | Automated tests. The visible test files cover auth, HePaid integration, and salary checkout. |

The small `__init__.py` files mark Python folders as packages so Python can import code from them. They can be empty and still be useful.

## The salary-to-savings flow we exercised

```text
User signs in with Supabase
        -> PaySplit returns an access token
        -> user calls a protected PaySplit route with that token
        -> a test salary payment is created and paid through HePaid checkout
        -> PaySplit verifies payment with HePaid (the redirect alone is not trusted)
        -> confirmed salary is recorded in the collection ledger account
        -> active percentage/fixed rules are applied once
        -> savings allocation is credited to the selected wallet
        -> GET balances and transactions show the result
```

The tested example reconciled: **₦5,000 salary = ₦4,500 left in collection + ₦500 added to the savings wallet**. The 10% rule was used. A separate preview of `salary_amount=500000` correctly showed ₦50,000 allocated and ₦450,000 unallocated; that was a calculation preview and not the same ₦5,000 payment.

`POST /api/v1/splits/preview` only calculates; it moves no money. `POST /api/v1/splits/execute` works from a completed salary transaction reference, not from a typed salary amount. A stable cycle key prevents the same salary transaction from being split a second time. `GET /api/v1/balances` shows ledger account totals.

## Authentication and KYC

Supabase Auth is used for registration and login. Login returns an access token. Swagger's **Authorize** button accepts that token, and then protected endpoints can identify the signed-in user.

The current Ninja sandbox KYC route is `POST /api/v1/kyc/verify`. It sends the submitted NIN/BVN and name to Ninja's sandbox over HTTPS, stores the verification result/reference, and does not save the submitted ID number in PaySplit. The sandbox test NIN used was `77777777777`, with first name `James` and last name `Bond`. The account's KYC status was confirmed as `verified`, tier `1` through `GET /api/v1/kyc/status`. The Ninja dashboard account available during setup was marked `end-user`, so its Hosted KYC menu was not available; direct sandbox verification was used instead.

## Main routes in plain language

- `POST /api/v1/auth/register` and `POST /api/v1/auth/login`: create an account and sign in.
- `GET /api/v1/me`: return the signed-in user's ID and email.
- `/api/v1/wallets`: create/list/update/delete savings wallets.
- `/api/v1/beneficiaries`: create/list/update/delete payees.
- `/api/v1/split-rules`: create/list/update/delete fixed or percentage allocation rules.
- `POST /api/v1/kyc/verify`, `GET /api/v1/kyc/status`: perform sandbox ID verification and read the saved KYC result.
- `POST /api/v1/salary/checkout`, `POST /api/v1/salary/checkout/{reference}/verify`: create HePaid sandbox checkout and verify the payment outcome.
- `/api/v1/collection-account` and `/api/v1/webhooks/paystack`: Paystack test dedicated-account collection routes.
- `POST /api/v1/splits/preview`, `POST /api/v1/splits/execute`: preview a rule calculation or execute a split for an already-confirmed salary.
- `GET /api/v1/balances`, `GET /api/v1/transactions`, receipt, CSV statement, and audit routes: view financial records.
- `/api/v1/webhooks/hepaid`, `/api/v1/webhooks/paystack`, `/api/v1/webhooks/dojah`, `/api/v1/webhooks/ninja`: receive signed provider notifications where configured.

## Tools, platforms, and why they are here

- **Python** is the programming language.
- **FastAPI** defines the HTTP API and automatically generates OpenAPI/Swagger at `/docs` and `/openapi.json`.
- **Pydantic** validates API input and configuration.
- **SQLAlchemy** maps Python model classes to PostgreSQL tables and runs database queries.
- **PostgreSQL/Supabase** stores application records; Supabase Auth manages user accounts and sessions.
- **HePaid test environment** supplied the hosted checkout payment tested in the ₦5,000 example.
- **Ninja sandbox** supplied test Nigerian ID verification.
- **Paystack test mode** is integrated for test collection accounts, webhooks, and beneficiary payouts; the DVA/payout path was not demonstrated end-to-end in the test described above.
- **Render** hosts the API at the public URL. Its free service may sleep when idle and take longer on the first request.
- **GitHub** stores the project repository and supplies code to Render for deployment.
- **Swagger UI** is the browser tool used to exercise API routes without building a frontend.
- **pytest** is the project's test runner. Fourteen tests passed earlier in the work; after the latest Ninja route changes, Python compilation passed, but pytest could not be rerun in this local environment because pytest was not installed there.

## What still needs to be done / limits to understand

1. Record and share the required 3–5 minute demo video. `DEMO_SCRIPT.md` gives a walkthrough; keep keys and access tokens hidden.
2. Paystack dedicated virtual-account assignment and outgoing bank payouts have code, but were not proven in the same live sandbox walkthrough as the HePaid-to-wallet salary split.
3. Ninja hosted KYC links are optional and need a hosted-flow-enabled account. The direct Ninja sandbox verification route is the KYC route that was tested.
4. Tier 2 KYC administration and a complete email-notification workflow are not finished. The automatic split is triggered by confirmed provider events/verification, not a calendar scheduler running independently.
5. The project is an assessment/demo system, not a production-ready financial product.

## Start teaching me with this prompt

> Teach me the PaySplit project using `PROJECT_HANDOVER_FOR_TUTOR.md`. I am a beginner. Start by explaining what a backend API is and how a request reaches `app/api/v1/endpoints.py`. Teach in short sections, connect each idea to a file and one real route, ask me a small question after each section, and wait for my response before continuing. Do not change files or assume I know programming terms.
