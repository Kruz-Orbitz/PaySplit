# PaySplit API demo (3–5 minutes)

## Before recording

- Open the deployed API docs: https://paysplit-0eec.onrender.com/docs
- Confirm the Render service is Live and uses the latest `main` commit.
- Use the HePaid test key and a test checkout only. Do not show `.env`, passwords, API keys, access tokens, or database connection strings on screen.
- A wallet and active split rule already exist for the demo account. The rule allocates 10% of salary to that wallet.

## Recording outline

### 0:00–0:30 — Introduce the API

Say: “PaySplit is a backend API for salary collection and rule-based salary allocation. Web and mobile clients use the same documented API.”

Show `/health` and `/docs`. Briefly point out authentication, wallets, split rules, salary checkout, verification, and transaction endpoints.

### 0:30–1:10 — Authenticate and show the wallet

Use `POST /api/v1/auth/login` with the demo account. Keep the token response hidden. Authorize Swagger with the access token, then run:

- `GET /api/v1/me`
- `GET /api/v1/wallets`
- `GET /api/v1/split-rules`

Say: “Protected routes require a Supabase access token. The wallet has a 10% savings rule.”

### 1:10–1:40 — Preview the allocation

Run `POST /api/v1/splits/preview` with `salary_amount=5000`.

Show the 10% allocation of ₦500 and the remaining unallocated amount. Say: “The preview calculates the planned split without moving funds.”

### 1:40–3:30 — Collect and verify a sandbox salary

Run `POST /api/v1/salary/checkout` with an amount of `5000.00`, a demo customer name, and a fresh `Idempotency-Key`.

Open the returned `checkoutUrl` in a new tab. Confirm the checkout says **Test**, complete it with a provider sandbox method, then return to Swagger. Run `POST /api/v1/salary/checkout/{reference}/verify` using the reference from the checkout response.

Show `credited: true` and the completed `split_cycle` allocation for ₦500. Explain that the backend verifies the provider result before crediting the ledger and automatically applying the active rules.

### 3:30–4:15 — Confirm the money record

Run `GET /api/v1/wallets`, `GET /api/v1/balances`, and `GET /api/v1/transactions`.

Show the wallet balance increase and the salary/split transaction records. Say: “The balance change and transaction history make the allocation auditable.”

### 4:15–4:30 — Close

Say: “The API is deployed on Render, the OpenAPI docs are public, and the project README explains setup, architecture, and tool choices.”

## Recording safety

- Hide or crop the Login response before recording; it contains access and refresh tokens.
- Never show secret environment variables or real customer/bank details.
- Only use a checkout page visibly marked **Test**. Do not initiate a real bank transfer or use a personal card.
