from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.types import TypeDecorator, String
from app.core.config import settings


def _fernet() -> Fernet:
    if not settings.DATA_ENCRYPTION_KEY:
        raise RuntimeError("DATA_ENCRYPTION_KEY must be configured to read or write encrypted personal data")
    try:
        return Fernet(settings.DATA_ENCRYPTION_KEY.encode())
    except Exception as exc:
        raise RuntimeError("DATA_ENCRYPTION_KEY must be a valid Fernet key") from exc


def encrypt_value(value: str) -> str:
    return "enc:" + _fernet().encrypt(value.encode()).decode()


def decrypt_value(value: str) -> str:
    if not value.startswith("enc:"):
        return value  # allows the migration tool to read legacy plaintext before encrypting it
    try:
        return _fernet().decrypt(value[4:].encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("Cannot decrypt stored bank account data; check the configured encryption key") from exc


class EncryptedString(TypeDecorator):
    impl = String(255)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.startswith("enc:"):
            return value
        return encrypt_value(value)

    def process_result_value(self, value, dialect):
        return decrypt_value(value) if value is not None else None
