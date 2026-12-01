# AquaFoods database

PostgreSQL schema resources live here. The application stores its current master data as one JSONB document in `app_data`; this keeps the existing API stable while leaving a clear path to normalized tables.

```powershell
$env:DATABASE_URL = "postgresql://postgres:password@localhost:5432/abc_seafoods"
psql $env:DATABASE_URL -f database/schema.sql
```
