# Setup

## Backend

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DATABASE_URL = "postgresql://postgres:password@localhost:5432/abc_seafoods"
.\.venv\Scripts\python.exe -m app.main
```

## Frontend

```powershell
cd frontend
npm install
npm run dev
```

## QuickBooks Outbox & Payment Worker (Windows)

Run the QuickBooks worker in a separate PowerShell terminal (outside Flask/Gunicorn request threads) from the repository root:

```powershell
# Process currently due invoice outbox jobs and sync QuickBooks payments once and exit
.\backend\.venv\Scripts\python.exe backend/qbo_worker.py --once

# Single pass for payment synchronization only
.\backend\.venv\Scripts\python.exe backend/qbo_worker.py --once --payments-only

# Continuous background polling loop (outbox every 10s, payments every 30s)
.\backend\.venv\Scripts\python.exe backend/qbo_worker.py --poll-interval 10 --payment-interval 30
```