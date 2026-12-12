# PaySplit API demo (3-5 minutes)

## Purpose

Use the existing sandbox records. Do not create another checkout or execute another split during the recording.

## Before recording

- Open the deployed API docs: https://paysplit-0eec.onrender.com/docs
- Confirm the Render service is live.
- Authorize Swagger before recording if needed, then close the authorization dialog. Never show access tokens, passwords, API keys, or .env.
- The demo account already has verified Ninja sandbox KYC (tier 1), a savings wallet, an active 10% rule, and a completed 5000 NGN sandbox salary/split example.

## Recording outline

### 0:00-0:35 - Introduce the API

Say: "PaySplit is a backend API for receiving salary and allocating it with user-defined rules. A separate web or mobile app can use these same documented routes."

Show https://paysplit-0eec.onrender.com/health and then /docs. Point out authentication, wallets, split rules, KYC, salary checkout, and transaction routes.

### 0:35-1:15 - Show the account setup

Run GET /api/v1/kyc/status, GET /api/v1/wallets, and GET /api/v1/split-rules.

Say: "This demo account is verified at tier 1. It has a savings wallet and a rule that allocates 10 percent of confirmed salary to that wallet."

### 1:15-2:00 - Preview the rule

Run POST /api/v1/splits/preview with salary_amount=5000.

Show 500 NGN allocated and 4500 NGN unallocated.

Say: "Preview only calculates the planned allocation. It does not move money."

### 2:00-3:15 - Show the completed test records

Run GET /api/v1/transactions.

Point out the completed salary_in record and the completed split record. Say: "These records are from a sandbox checkout and split that I completed earlier; I am not making another payment in this recording."

### 3:15-4:15 - Reconcile the balances

Run GET /api/v1/balances.

Show 4500 NGN in collection and 500 NGN in the wallet.

Say: "The amounts reconcile: 4500 in collection plus 500 in savings equals the 5000 salary. The ledger and transaction history record the movement."

### 4:15-4:30 - Close

Say: "The API is deployed on Render, its routes are documented in Swagger, and the README explains the architecture and tool choices."

## Recording safety

- Keep Swagger authorization details hidden throughout the recording.
- Use only sandbox test records. Do not enter real identity or payment information.
- Do not show environment variables, API keys, passwords, or database URLs.
