# Local development runbook — Member 1 (Gorantla Samhitha)

This runbook starts PostgreSQL, applies schema/migrations/indexes, generates the fictional dataset, creates the employee-grouped split, loads the database, and runs the test suite on Windows PowerShell.

## One-command database setup

After installing dependencies as shown in the root README, open PowerShell at the repository root and run:

```powershell
.\scripts\setup.ps1
```

The script:
1. Starts the PostgreSQL service with Docker Compose and waits for its health check.
2. Applies `sql/schema.sql`, both additive SQL migrations, and `sql/indexes.sql`.
3. Generates seed-58 synthetic data.
4. Creates the employee-grouped development/sealed-test split.
5. Loads claims, bills and 50,000 history rows.

It does not remove the Docker volume. The loader uses conflict handling for existing claims/bills and refreshes the synthetic `claims_history` table. Run it only against the local hackathon development database.

## Prerequisites

- Git
- Python 3.11+ and project dependencies installed from `requirements-lock.txt`
- Docker Desktop with the Linux engine running
- PowerShell opened at the repository root


- Git
- Python 3.13 or compatible Python version
- Docker Desktop with the Linux engine running
- PowerShell opened at the repository root

## 1. Get the latest code

```powershell
git pull origin main
```

## 2. Start PostgreSQL

Start Docker Desktop and wait until its engine is running. Then:

```powershell
docker info
docker compose up -d db
docker compose ps
```

Wait until the `valuehealth-postgres` container reports `healthy`.

The Compose service publishes PostgreSQL on `localhost:5432`. Local defaults are database `valuehealth`, user `valuehealth`, and password `valuehealth_local`. For a non-local environment, set `POSTGRES_PASSWORD` before starting the service and keep secrets out of Git.

The schema and indexes are applied automatically when PostgreSQL initializes a new, empty data volume. If the volume already exists, changing the SQL files does not automatically rerun initialization scripts. Apply later schema changes with explicit migrations.

## 3. Apply schema migration to an existing database

Fresh databases already include the generated `bills.manager_note` column through `sql/schema.sql`. For an existing Docker volume, apply the additive migration once:

```powershell
docker exec -i valuehealth-postgres psql -v ON_ERROR_STOP=1 -U valuehealth -d valuehealth < sql/migrations/001_add_bill_manager_note.sql
```

The migration derives the queryable column from `bills.raw_bill->>'manager_note'`; it preserves existing bill payloads.

## 4. Install Python dependency

```powershell
py -m pip install -r requirements.txt
```

## 5. Generate and split synthetic data

```powershell
py scripts/generate_data.py
py scripts/split_data.py
```

The generator uses seed 58. It creates 100 claims, 100 bill records, and 50,000 synthetic history rows. The split script creates development and sealed-test claim files. Do not inspect or tune against the sealed test set during development.

## 6. Load data into PostgreSQL

```powershell
py scripts/load_data.py
```

Expected initial load summary: 100 claims, 97 stored bills, and 50,000 history rows. Three of the generated bills are deliberate exact duplicates and are skipped by the unique duplicate-key index through conflict handling.

## 7. Verify table counts

```powershell
docker exec -it valuehealth-postgres psql -U valuehealth -d valuehealth -c "SELECT COUNT(*) FROM claims;"
docker exec -it valuehealth-postgres psql -U valuehealth -d valuehealth -c "SELECT COUNT(*) FROM bills;"
docker exec -it valuehealth-postgres psql -U valuehealth -d valuehealth -c "SELECT COUNT(*) FROM claims_history;"
```

Expected counts after the seed-58 load: 100, 97, and 50,000 respectively.

## 8. Run database integration tests

```powershell
py -m unittest discover -s tests -v
```

The tests connect to the local database using `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` if set; otherwise they use the local defaults above. The current test suite checks duplicate rejection, daily meal-cap detection, generated manager-note projection, foreign keys, travel-date constraints, positive amount constraints, and valid category constraints.

## 9. Useful SQL checks

Daily meal totals above ₹800:

```sql
SELECT c.employee_id, b.bill_date, SUM(b.amount) AS daily_meal_total
FROM bills b
JOIN claims c ON c.claim_id = b.claim_id
WHERE b.category = 'meal'
GROUP BY c.employee_id, b.bill_date
HAVING SUM(b.amount) > 800
ORDER BY daily_meal_total DESC;
```

Employee history lookup:

```sql
EXPLAIN ANALYZE
SELECT *
FROM claims_history
WHERE employee_id = 'EMP025'
ORDER BY bill_date DESC
LIMIT 20;
```

## 10. Stop PostgreSQL

```powershell
docker compose down
```

This stops and removes the container but preserves the named database volume. To remove the volume as well, `docker compose down -v` is destructive and permanently deletes the local database contents. Do not run it unless you intentionally want to reset the database.

## Troubleshooting

- **Cannot connect to Docker API:** Open Docker Desktop and wait for the engine to finish starting; then retry `docker info`.
- **Container is unhealthy:** Run `docker compose logs db` and inspect the PostgreSQL startup error.
- **Port 5432 already allocated:** Stop the other local PostgreSQL service or change the host-side port mapping and matching `DB_PORT`.
- **Tables are missing after editing schema SQL:** Existing Docker volumes do not rerun initialization scripts. Use a reviewed migration; do not delete the volume unless its data can be discarded.
- **Python cannot connect:** Check that the container is healthy and that the DB environment variables match the Compose configuration.
