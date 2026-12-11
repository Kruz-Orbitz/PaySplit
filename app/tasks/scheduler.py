"""Salary cycles are triggered by explicit idempotent API calls for this MVP.

Do not start APScheduler inside the web process: multi-worker deployments and
sleeping free instances can run the same job zero or multiple times. Add a
durable external worker/cron runner that calls the cycle service after a
provider-confirmed credit.
"""
