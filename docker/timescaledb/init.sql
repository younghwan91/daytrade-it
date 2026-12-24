-- Runs once, on an empty data volume. Tables come from Alembic (`uv run alembic upgrade head`).
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;
