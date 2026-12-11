from fastapi.testclient import TestClient

from app.api.v1 import endpoints
from app.core.config import settings
from app.main import app


def test_signup_diagnostic_maps_supabase_email_rate_limit(monkeypatch):
    class Auth:
        @staticmethod
        def sign_up(_credentials):
            raise RuntimeError("Email rate limit exceeded")

    class Client:
        auth = Auth()

    monkeypatch.setattr(settings, "SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_KEY", "sb_publishable_unit")
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(endpoints, "create_client", lambda *_args: Client())

    response = TestClient(app).post(
        "/api/v1/auth/register",
        json={"email": "demo@example.com", "password": "unit-test-password"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Supabase email rate limit reached; wait before retrying."


def test_signup_diagnostic_is_generic_outside_development(monkeypatch):
    class Auth:
        @staticmethod
        def sign_up(_credentials):
            raise RuntimeError("Email rate limit exceeded")

    class Client:
        auth = Auth()

    monkeypatch.setattr(settings, "SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_KEY", "sb_publishable_unit")
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(endpoints, "create_client", lambda *_args: Client())

    response = TestClient(app).post(
        "/api/v1/auth/register",
        json={"email": "demo@example.com", "password": "unit-test-password"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Registration failed; check the email and password requirements."


def test_signup_diagnostic_redacts_email_and_password_in_development(monkeypatch):
    class Auth:
        @staticmethod
        def sign_up(_credentials):
            raise RuntimeError(
                "provider error for demo@example.com; credential value is super-secret"
            )

    class Client:
        auth = Auth()

    monkeypatch.setattr(settings, "SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_KEY", "sb_publishable_unit")
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(endpoints, "create_client", lambda *_args: Client())

    response = TestClient(app).post(
        "/api/v1/auth/register",
        json={"email": "demo@example.com", "password": "super-secret"},
    )

    detail = response.json()["detail"]
    assert response.status_code == 400
    assert "provider error" in detail
    assert "demo@example.com" not in detail
    assert "super-secret" not in detail
