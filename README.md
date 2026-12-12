# PaySplit API MVP

New to the codebase? Start with the beginner [project handover and tutoring guide](PROJECT_HANDOVER_FOR_TUTOR.md).

FastAPI service for Supabase-authenticated users, KYC-gated Paystack test dedicated virtual accounts, optional HePaid test hosted checkout, provider-confirmed salary credits, wallet/beneficiary split rules, an auditable double-entry ledger, Paystack test transfers, receipts, statements, and audit history. NGN values are stored as decimal naira and converted to integer kobo at payment-provider boundaries.

## Run locally

1. Copy `.env.example` to `.env`. Set PostgreSQL, Supabase project URL and **publishable/anon** key, allowed `CORS_ORIGINS`, a strong `SECRET_KEY`, a valid Fernet `DATA_ENCRYPTION_KEY`, and a Paystack **test** secret key beginning `sk_test_`. Generate the Fernet key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Back it up securely; losing it makes stored bank account numbers unreadable. For HePaid hosted checkout, optionally configure a test key in `HEPAID_SECRET_KEY` and an HTTPS client return URL in `HEPAID_CALLBACK_URL`. Never share credentials in chat or use Supabase service-role keys in clients.
2. Activate `venv` and install `requirements.txt`.
3. Run `python create_tables.py`. It creates the new tables, adds columns to the existing PostgreSQL schema, and encrypts legacy beneficiary bank account numbers.
4. Start `python -m uvicorn app.main:app --reload`; open `/docs`.

Supabase Auth handles registration, login, access-token checks, and password-reset email. Protected requests use `Authorization: Bearer <access_token>`.

## Demo flow

1. Register and log in at `/api/v1/auth/register` and `/api/v1/auth/login`.
2. Verify a Nigerian test identity with Ninja's sandbox using `POST /api/v1/kyc/verify`. Ninja hosted KYC links can also be enabled with a hosted flow ID when the account has that feature.
3. Create a Paystack test collection account with `/api/v1/collection-account`. This request needs name, phone, BVN, the user's account number and bank code, and explicit consent. These identity/bank fields are sent to Paystack over HTTPS for account validation and are not stored by PaySplit.
4. Wait for Paystack assignment webhooks, then get the assigned account from `GET /api/v1/collection-account`. Send a sandbox bank transfer to the displayed test DVA using Paystack's demo bank app.
5. Add savings wallets, beneficiaries, and fixed or percentage split rules. Preview with `/api/v1/splits/preview?salary_amount=600000`.
6. Before the next salary arrives, add savings wallets, beneficiaries, and fixed or percentage split rules. When a provider-confirmed salary credit is recorded, PaySplit automatically executes the active rules once. Wallet allocations post internally. Beneficiary allocations are reserved and dispatched as Paystack test transfers; final status is recorded from a verified transfer webhook. `POST /api/v1/splits/execute?salary_reference=<reference>` remains available as an idempotent retry/reconciliation action. If Paystack transfer OTP is enabled, disable it for the test integration or the payout will wait for approval.
7. Show `/api/v1/balances`, `/api/v1/transactions`, `/api/v1/audit`, a transaction receipt, and `/api/v1/statements.csv`.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/wallets -H "Authorization: Bearer TOKEN" -H "Content-Type: application/json" -d '{"name":"Savings"}'
curl -X POST http://127.0.0.1:8000/api/v1/split-rules -H "Authorization: Bearer TOKEN" -H "Content-Type: application/json" -d '{"wallet_id":1,"rule_type":"percentage","amount":10}'
curl -X POST 'http://127.0.0.1:8000/api/v1/splits/preview?salary_amount=600000' -H "Authorization: Bearer TOKEN"
curl -X POST 'http://127.0.0.1:8000/api/v1/splits/execute?salary_reference=SALARY_REFERENCE' -H "Authorization: Bearer TOKEN" -H "Idempotency-Key: payroll-cycle-2026-12"
curl http://127.0.0.1:8000/api/v1/balances -H "Authorization: Bearer TOKEN"
```

## Provider configuration

### HePaid hosted checkout

`POST /api/v1/salary/checkout` uses the HePaid test endpoint, Bearer authentication, an `Idempotency-Key`, and integer kobo. It validates that HePaid returns Test mode with the expected reference, amount, and currency before returning `checkoutUrl`. After checkout, the client calls `POST /api/v1/salary/checkout/{reference}/verify`; PaySplit credits funds only after HePaid's server-to-server verify response says `Succeeded` with the exact expected amount and no refund. It does not trust the customer's redirect. The example response has `virtualAccountId: null`, so hosted checkout is not a dedicated salary account. HePaid funds can be allocated internally to savings wallets, but cannot fund Paystack bank payouts.

The optional `POST /api/v1/webhooks/hepaid` endpoint checks the raw-body `HePaid-Signature` (HMAC-SHA256, five-minute timestamp window), matches the event ID/type headers to the body, and deduplicates by event ID. It acknowledges test pings and ignores unrelated event types. For a matching payment event it verifies the current transaction with HePaid before crediting the ledger, and rejects live-mode events. Set `HEPAID_WEBHOOK_SECRET` to the `whsec_...` secret for a **test-mode** endpoint created in the HePaid console. Register a public HTTPS URL ending in `/api/v1/webhooks/hepaid`; the local server is not publicly reachable without a secure tunnel. Checkout-return verification remains available at `/api/v1/salary/checkout/{reference}/verify`. See HePaid's [webhook security and delivery guide](https://hepaid-docs.tobee.dev/webhooks) and [event types](https://hepaid-docs.tobee.dev/webhooks/event-types). For a DVA and bank payout demo, use the Paystack flow below.

### Paystack

This build is locked to Paystack test mode. Configure `PAYSTACK_SECRET_KEY` with a test secret, and configure the test webhook URL as `/api/v1/webhooks/paystack`. Prefer a Paystack webhook signing secret in `PAYSTACK_WEBHOOK_SECRET`; while it is not active, the handler verifies the legacy `X-Paystack-Signature` with the test API key. The handler verifies raw-body signatures, de-duplicates events, verifies inbound transactions with Paystack's API, checks the customer and kobo amount, and only credits NGN `charge.success` events from `dedicated_nuban` accounts. It also verifies final transfer state before settling or releasing a payout reservation.

For test DVAs, Paystack documents `preferred_bank: test-bank` and a demo-bank transfer flow. Paystack's DVA docs note that production assignment requires a configured business and may require identity validation for financial-services businesses; this app uses the single-step assignment API with BVN and bank-account validation data. The user's DVA becomes active only after the signed assignment webhook arrives. See Paystack's [DVA setup and webhook events](https://paystack.com/docs/v2/payments/channels/dedicated-virtual-accounts/create-and-assign-dedicated-virtual-accounts), [test DVA instructions](https://paystack.com/docs/v2/developer-tools/integration/test-payments), [transfer API](https://paystack.com/docs/api/transfer/), and [webhook signature guide](https://paystack.com/docs/payments/webhooks/).

The ledger checks that total outgoing beneficiary transfers do not exceed provider-confirmed PaySplit salary credits. Transfers use Paystack's business balance, never a user's external bank account. This is sandbox code only; live mode is deliberately blocked.

### Dojah

For Dojah, configure an EasyOnboard widget with BVN or NIN and liveness, set `DOJAH_WIDGET_ID`, subscribe `/api/v1/webhooks/dojah` to its webhook, and store the subscription secret in `DOJAH_WEBHOOK_SECRET`.

For a self-serve Nigeria sandbox, set `NINJA_API_KEY` to the sandbox secret key. `POST /api/v1/kyc/verify` sends the provided NIN/BVN and name to Ninja's sandbox verify endpoint and only stores the outcome and provider reference; the submitted ID number is not stored by PaySplit. The demo test identity is NIN `77777777777`, first name `James`, last name `Bond`; use only sandbox test data. Ninja's sandbox identity checks are free. The dashboard may not expose hosted KYC for every account type. If a hosted flow is available, configure `NINJA_FLOW_ID` (`vf_…`) and `NINJA_WEBHOOK_SECRET`; set its webhook URL to `https://<your-api-host>/api/v1/webhooks/ninja`. Then `POST /api/v1/kyc/session?country=NG` returns a one-time verification URL and the signed webhook updates the outcome. See [Ninja API docs](https://www.ninja.ng/docs/).

The MVP beneficiary limits are hard-coded at NGN 50,000 for tier 1 and NGN 200,000 for tier 2. These are demo values, not regulatory limits; tier 2 assignment is not yet exposed as an admin workflow.

## Routes and scope

- Auth: register, login, password reset, current user
- CRUD: wallets, beneficiaries, split rules
- Payments: Paystack collection account/webhooks/transfers and HePaid hosted checkout/verification
- KYC: Dojah session/status/webhook
- Records: transactions, receipts, CSV statements, audit history

OpenAPI is generated at `/openapi.json` and `/docs`. Pay-cycle execution is event-driven: a verified provider salary credit triggers its configured split rules in the same database transaction, with a stable cycle key preventing duplicate splits on webhook retries. This avoids an in-process timer and works with a sleeping web service because the provider webhook or verification request is the trigger. The included Render free-service template is for demos; free instances sleep after 15 minutes idle and can cold-start, so the first webhook request may be delayed ([Render free service limits](https://render.com/docs/free)).

## Tool-choice writeup

- **FastAPI** provides validated REST routes and OpenAPI for client teams.
- **Supabase Auth** provides identity and sessions; privileged keys stay server-side.
- **PostgreSQL + SQLAlchemy** provide relational state, uniqueness constraints, and a double-entry audit ledger.
- **Dojah EasyOnboard** provides hosted Nigerian BVN/NIN and liveness verification with signed result webhooks. **Ninja** provides sandbox identity verification and optional hosted KYC links with signed results.
- **Paystack test mode** provides test dedicated virtual accounts, inbound transfer events, transaction verification, and test transfers from the Paystack balance.
- **Provider-confirmed salary events** trigger the split engine automatically. The event and cycle key are stored in PostgreSQL so webhook retries do not run a cycle twice; in-process timer scheduling is avoided on sleeping or restarted web instances.

The HePaid docs provided describe hosted checkout, but not dedicated salary accounts or bank payouts. Paystack handles those two flows; HePaid is an optional hosted-checkout collection path.

See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for a 3–5 minute walkthrough of the deployed API and sandbox salary-splitting flow.

Demo video: [Watch the PaySplit demo](https://drive.google.com/file/d/18B1iOFiW7aQpxbGmDFz8b3Gh9btm2SX6/view?usp=sharing).
