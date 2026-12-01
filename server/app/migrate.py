"""Apply the existing SQL migration history without the Prisma CLI."""

from . import db


def migrate():
    with db.database() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(628814105)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS devforge_migrations (name text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
        )
        applied = {
            row["name"] for row in conn.execute("SELECT name FROM devforge_migrations")
        }
        if conn.execute("SELECT to_regclass('_prisma_migrations') AS t").fetchone()[
            "t"
        ]:
            applied.update(
                row["migration_name"]
                for row in conn.execute(
                    "SELECT migration_name FROM _prisma_migrations WHERE finished_at IS NOT NULL AND rolled_back_at IS NULL"
                )
            )
        for path in sorted((db.ROOT / "migrations").glob("*/migration.sql")):
            name = path.parent.name
            if name not in applied:
                conn.execute(path.read_text("utf-8-sig"))
                conn.execute(
                    "INSERT INTO devforge_migrations (name) VALUES (%s)", (name,)
                )


if __name__ == "__main__":
    db.open_db()
    try:
        migrate()
    finally:
        db.pool.close()
