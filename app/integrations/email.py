"""Minimal SMTP sender; auth reset email is handled by Supabase Auth."""
import smtplib
from email.message import EmailMessage
from app.core.config import settings


def send_email(to_address: str, subject: str, body: str) -> None:
    if not settings.SMTP_HOST or not settings.SMTP_PASSWORD or not settings.SMTP_FROM_EMAIL:
        raise RuntimeError("SMTP is not configured")
    message = EmailMessage()
    message["From"] = settings.SMTP_FROM_EMAIL
    message["To"] = to_address
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
        server.starttls()
        server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        server.send_message(message)
