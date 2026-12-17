# Starlette Example

An application built with **Starlette 1.10.0** and **SQLAlchemy 2.1.10**, using the asynchronous PostgreSQL driver `asyncpg`.

## Requirements

- Python 3.11 or later.
- PostgreSQL.
- Environment variables as defined in `.env.example`.

## Installation and Setup

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell:
# .venv\\Scripts\\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Create a PostgreSQL database and user, copy `.env.example` to `.env`, provide your actual connection credentials, replace `SECRET` with a random string at least 32 bytes long, and set `ALLOWED_HOSTS` to your domain.

You can generate a secret using the following command:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Create the tables in an **empty** database:

```bash
python -m db_startup.create_schema
```

Run the application:

```bash
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

For production, ensure you use HTTPS, set `DEBUG=false`, restrict access to your PostgreSQL instance, configure `ALLOWED_HOSTS` correctly, and retrieve your secret from a secure environment secret manager. The email-related variables (`FROM`, `MAIL_PASSWORD`, `TO_MAIL`) are optional; if they are not provided, email notifications will not be sent. ## Important Notes on the Database

`create_schema` calls only `metadata.create_all()`: it creates missing tables
but **does not modify existing tables or column types**. For a database that is
already deployed, use controlled Alembic migrations after performing a
backup. Do not run the demonstration function `db_startup.db.on_app_startup()`
in a production environment, as it adds test records.

The `on_app_shutdown()` function in `db_startup/db.py` only closes the
connection pool. Dropping tables during a standard application shutdown
is prohibited.

## Architectural Notes

- The SQLAlchemy session is created via `async_sessionmaker`; queries utilize
`select()` and `AsyncSession`.
- Files are uploaded to `static/upload`, while CSV dumps are saved to `exports`.
- WebSocket channels track presence within the process memory. If multiple
worker processes are used, the state of the rooms is not shared; horizontal
scaling would require Redis (pub/sub) or a separate message broker.