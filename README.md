# AquaFoods Operations Platform

Full-stack seafood sourcing and fulfillment operations application.

## Structure

- `frontend/` React/Vite operations console
- `backend/` Flask API with PostgreSQL support and SQLite test fallback
- `database/` PostgreSQL schema and database documentation
- `scripts/` repeatable operational commands
- `docs/` architecture, setup, and API notes

See [`docs/architecture.md`](docs/architecture.md) for the detailed folder layout and ownership rules.

## Quick start

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DATABASE_URL = "postgresql://postgres:password@localhost:5432/abc_seafoods"
.\.venv\Scripts\python.exe -m app.main
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

SQLite remains available automatically when `DATABASE_URL` is not set.
