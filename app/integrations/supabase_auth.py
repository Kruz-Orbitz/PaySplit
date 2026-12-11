"""Server-side wrapper around Supabase Auth using the configured publishable key."""
from supabase import create_client
from app.core.config import settings


def client():
    if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
        raise RuntimeError("Supabase Auth is not configured")
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY)


def register(email: str, password: str):
    return client().auth.sign_up({"email": email, "password": password})


def login(email: str, password: str):
    return client().auth.sign_in_with_password({"email": email, "password": password})


def get_user(access_token: str):
    return client().auth.get_user(access_token).user


def send_password_reset(email: str):
    return client().auth.reset_password_email(email)
