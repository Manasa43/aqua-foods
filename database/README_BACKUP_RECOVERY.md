# AquaFoods Database Reliability, Backups & Disaster Recovery Guide

## 1. Overview & Strategy

This document establishes the production database reliability, connection pooling, automated backup, restoration, and disaster recovery standards for the **AquaFoods cold-chain ERP platform**.

PostgreSQL serves as the single source of truth for business-critical operational data, including customer profiles, inventory lots, warehouse staging, customer orders, local invoices, payment allocations, and asynchronous QuickBooks Online (QBO) outbox synchronization states.

---

## 2. Core Architectural Distinctions: Backups vs PITR

To maintain architectural clarity and compliance, the platform distinguishes between three distinct recovery tiers:

| Tier | Tooling | Data Scope | RPO (Recovery Point Objective) | Recovery Capability |
| :--- | :--- | :--- | :--- | :--- |
| **Logical Backups** | `pg_dump -F c` | Point-in-time logical snapshot of schema, tables, and rows in compressed custom format. | Periodic (e.g. daily, hourly). Data between snapshots is not captured. | Portable across PostgreSQL versions; supports table-level and selective restoration. |
| **Full Database Restoration** | `pg_restore` | Complete reconstruction of database objects, schema migrations, and table rows from a `.dump` archive. | Reverts database state to the exact moment the backup snapshot was taken. | Restores a whole database or specific schemas/tables into a target database. |
| **Point-in-Time Recovery (PITR)** | `pg_basebackup` + Continuous WAL Archiving | Continuous stream of PostgreSQL Write-Ahead Logs (WAL) combined with full filesystem base backups. | Sub-second (transactions replayed up to exact timestamp or LSN before failure). | Allows rewinding the database to an arbitrary point in time (e.g., 5 seconds before an accidental `DROP TABLE` or logical corruption). |

> [!IMPORTANT]
> **`pg_dump` DOES NOT support Point-in-Time Recovery (PITR).**
> A `pg_dump` snapshot is a point-in-time logical export. It does not record transaction deltas or WAL streams that occur after the dump completes. Point-in-time recovery requires continuous WAL archiving enabled on the PostgreSQL database server.

---

## 3. Connection Pooling Architecture & Sizing Guide

AquaFoods uses the official `psycopg_pool` package for Psycopg 3 (`ConnectionPool`), configured in [connection.py](file:///c:/Users/Manasa/OneDrive/Desktop/aquafoods/backend/app/database/connection.py).

### Key Architectural Capabilities
1. **`close_returns=True` Semantics**:
   When callers invoke `conn.close()` in standard `finally:` blocks or context managers, the connection is not physically disconnected. Instead, `conn.close()` safely returns the connection to the pool.
2. **Automatic Transaction Rollback**:
   If a request aborts or forgets to commit, `psycopg_pool` automatically inspects `conn.pgconn.transaction_status`. Any connection returned in `INTRANS` or `INERROR` status is automatically rolled back (`conn.rollback()`), preventing transaction or advisory lock leakage between requests.
3. **Prefork / Gunicorn Safety**:
   The connection pool is lazily initialized per-process. A PID check (`_pool_pid != os.getpid()`) detects process forks (e.g. Gunicorn master spawning worker processes) and ensures each worker process instantiates its own dedicated connection pool. Child processes never share socket file descriptors.
4. **Direct Connection Option**:
   The `connect_direct(config)` helper provides direct, unpooled PostgreSQL connections for startup schema migrations, database setup, and backup tools.

### Sizing Formula & Connection Budget

In production, multiple application worker processes run concurrently. The total possible PostgreSQL connection count is calculated as:

$$\text{Total Connections} = (\text{WEB\_CONCURRENCY} \times \text{DB\_POOL\_MAX\_SIZE}) + \text{Background Workers} + \text{DBA / Superuser Buffer}$$

| Parameter | Default Value | Description |
| :--- | :--- | :--- |
| `DB_POOL_MIN_SIZE` | `2` | Minimum warm connections kept open per worker process. |
| `DB_POOL_MAX_SIZE` | `10` | Maximum connections allowed per worker process pool. |
| `DB_POOL_TIMEOUT` | `30.0` | Seconds to wait before raising `PoolTimeout` if pool is exhausted. |
| `WEB_CONCURRENCY` | `4` | Number of Gunicorn worker processes. |

**Example Production Calculation**:
- 4 Gunicorn workers $\times$ 10 connections = 40 connections
- 1 QBO Outbox Worker thread = 1 connection
- 1 Backup runner = 1 connection
- **Total Peak Application Connections** = **42 connections**

With PostgreSQL's default `max_connections = 100`, **42 connections** utilizes only 42% of the database capacity, safely leaving **58 connection slots** for PostgreSQL background processes, replication slots, and administrative superuser access.

---

## 4. Automated Backup Procedure (`database/scripts/backup.py`)

The automated backup utility is located at [database/scripts/backup.py](file:///c:/Users/Manasa/OneDrive/Desktop/aquafoods/database/scripts/backup.py).

### Features
- **PostgreSQL Custom Format (`-F c`)**: Compressed, checksummed, and compatible with parallel multi-threaded restore.
- **Credential Protection**: Reads database credentials from `DATABASE_URL` and passes passwords strictly via the `PGPASSWORD` subprocess environment variable. Passwords are never placed on command-line arguments and are redacted from all log streams.
- **Non-Overwriting File Naming**: Generates unique files: `aquafoods_backup_YYYYMMDD_HHMMSS.dump`. Existing files are never overwritten.
- **Two-Stage Verification**:
  1. Validates file existence and non-zero byte size.
  2. Runs `pg_restore --list` against the generated archive to verify archive integrity and Table of Contents (TOC).
- **SHA-256 Checksum**: Generates companion manifest `aquafoods_backup_YYYYMMDD_HHMMSS.dump.sha256` for cryptographic integrity verification.
- **Fail-Safe Retention Policy**:
  - Automatically purges backups older than `BACKUP_RETENTION_DAYS` (default `7`).
  - Guarantees `MIN_BACKUPS_TO_KEEP` (default `3`): **the newest valid backups are never deleted**, even if older than the retention threshold.
  - Skips retention pruning completely if the backup attempt fails.

### Running a Manual Backup
```bash
# Run backup using environment configuration from .env
python database/scripts/backup.py

# Run backup with explicit retention and output directory
python database/scripts/backup.py --backup-dir /var/backups/aquafoods --retention-days 14 --min-backups 5
```

---

## 5. Automated Scheduling Configuration

### Option A: Linux Systemd Timer (Recommended for Production)

1. Create service unit `/etc/systemd/system/aquafoods-backup.service`:
```ini
[Unit]
Description=AquaFoods PostgreSQL Automated Backup
After=network.target postgresql.service

[Service]
Type=oneshot
User=aquafoods
WorkingDirectory=/opt/aquafoods
EnvironmentFile=/opt/aquafoods/backend/.env
ExecStart=/opt/aquafoods/backend/.venv/bin/python database/scripts/backup.py
StandardOutput=journal
StandardError=journal
```

2. Create timer unit `/etc/systemd/system/aquafoods-backup.timer`:
```ini
[Unit]
Description=Daily AquaFoods Database Backup Timer

[Timer]
OnCalendar=*-*-* 02:00:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
```

3. Enable and activate the timer:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now aquafoods-backup.timer
sudo systemctl list-timers --all | grep aquafoods
```

### Option B: Linux Crontab
Add the following line to `crontab -e`:
```bash
0 2 * * * cd /opt/aquafoods && backend/.venv/bin/python database/scripts/backup.py >> /var/log/aquafoods/backup.log 2>&1
```

### Option C: Windows Task Scheduler
In Windows PowerShell (Run as Administrator):
```powershell
$Action = New-ScheduledTaskAction `
    -Execute "C:\Users\Manasa\OneDrive\Desktop\aquafoods\backend\.venv\Scripts\python.exe" `
    -Argument "database\scripts\backup.py" `
    -WorkingDirectory "C:\Users\Manasa\OneDrive\Desktop\aquafoods"

$Trigger = New-ScheduledTaskTrigger -Daily -At 2:00AM

$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName "AquaFoods_Daily_Database_Backup" `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "AquaFoods automated daily PostgreSQL backup and retention purge"
```

---

## 6. Safe Database Restoration Playbook (`database/scripts/restore.py`)

The restoration utility is located at [database/scripts/restore.py](file:///c:/Users/Manasa/OneDrive/Desktop/aquafoods/database/scripts/restore.py).

### Guardrails & Safety Rules
1. **Permanent Production Block**: Direct restoration into the configured production database (e.g. `abc_seafoods`) is **PERMANENTLY PROHIBITED under all circumstances** to safeguard live business data.
2. **Canonical Identity Validation**: Production identity is determined from the canonical environment variable `DATABASE_URL`. CLI overrides cannot bypass this protection. If production identity cannot be verified, restoration is aborted fail-closed.
3. **Isolated Test Target Default**: Restoration defaults strictly to `aquafoods_test_restore` (or `POSTGRES_RESTORE_TEST_DB`).
4. **Prohibition of `--clean` on Production**: Destructive drop statements (`--clean`) are hard-blocked against production targets.
5. **Pre-Restoration Verification**: Validates archive existence, non-zero size, SHA-256 checksum match, and TOC readability before issuing any restore commands.
6. **Post-Restoration Integrity Check**: Connects to the target database and verifies that schema migrations were applied and that core business tables (`customers`, `orders`, `invoices`, `users`) exist.

### Standard Verification Restoration
```bash
# Safely restore backup archive into an isolated test verification database
python database/scripts/restore.py database/backups/aquafoods_backup_20261116_020000.dump --target-db aquafoods_test_restore
```

### Production Disaster Recovery Protocol
Because direct restoration into production is permanently blocked to prevent catastrophic data corruption, disaster recovery follows a verified staging procedure:
1. Restore the backup archive into a dedicated recovery/staging database:
   ```bash
   python database/scripts/restore.py <backup_archive>.dump --target-db aquafoods_recovery_staging
   ```
2. Validate application integrity and reconciliation against `aquafoods_recovery_staging`.
3. Promote the verified staging database to production via administrative DBA cutover (e.g. database rename or connection string cutover).

---

## 7. Point-in-Time Recovery (PITR) Setup (Future Capability)

For zero-data-loss disaster recovery, PostgreSQL can be configured with continuous Write-Ahead Log (WAL) archiving and physical base backups.

### Server Requirements (`postgresql.conf`)
```ini
# Continuous WAL archiving
wal_level = replica
archive_mode = on
archive_command = 'test ! -f /mnt/wal_archive/%f && cp %p /mnt/wal_archive/%f'
archive_timeout = 300  # Force a WAL switch every 5 minutes
```

### Base Backup Creation (`pg_basebackup`)
Base backups copy physical database cluster blocks:
```bash
pg_basebackup -h localhost -p 5432 -U postgres -D /mnt/backups/base_backup_$(date +%Y%m%d) -Ft -z -P
```

### PITR Replay Process
1. Stop the PostgreSQL service.
2. Move the damaged data directory: `mv /var/lib/postgresql/data /var/lib/postgresql/data.broken`.
3. Restore the base backup into `/var/lib/postgresql/data`.
4. Create `/var/lib/postgresql/data/recovery.signal`.
5. Append recovery parameters to `/var/lib/postgresql/data/postgresql.conf`:
   ```ini
   restore_command = 'cp /mnt/wal_archive/%f %p'
   recovery_target_time = '2026-11-16 14:30:00 UTC'
   recovery_target_action = 'promote'
   ```
6. Start PostgreSQL. The server will replay all WAL records up to the exact target second and promote itself to primary.

