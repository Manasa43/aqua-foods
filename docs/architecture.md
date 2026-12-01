# Architecture

The project has a Vite React frontend and Flask Python backend. PostgreSQL is selected with `DATABASE_URL`; SQLite remains available as a local fallback for tests and offline development.

The current master data is persisted as JSONB in `app_data`. Frontend API calls are centralized in `frontend/src/services`. The Flask application is exposed by `backend/app/main.py`; HTTP endpoints live in `backend/app/api/`, while database access, validation, and domain operations live in their own packages under `backend/app/`.

## Repository layout

```text
abc_seafoods/
├── backend/
│   ├── app/
│   │   ├── api/          # Flask routes and API setup
│   │   ├── database/     # connections and persistence
│   │   ├── schemas/      # request validation
│   │   ├── services/     # domain operations
│   │   └── main.py       # application entry point
│   ├── data/             # local runtime data (not committed)
│   ├── tests/            # backend tests
│   └── requirements.txt
├── database/             # PostgreSQL schema and database notes
├── docs/                 # setup, API, and architecture documentation
├── frontend/             # React/Vite web application
└── scripts/              # repeatable project commands
```
