from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from app.core.config import settings


if not settings.DATABASE_URL:
    raise ValueError("DATABASE_URL is missing from your .env file")


database_url = settings.DATABASE_URL.replace(
    "postgresql://", "postgresql+psycopg2://", 1
)

engine = create_engine(database_url, pool_pre_ping=True)


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
