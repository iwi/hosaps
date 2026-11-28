"""Database maintenance: `python -m app.db.cli migrate|backup|status`."""

import sys

from app.config import get_settings
from app.db.database import Database


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    settings = get_settings()
    db = Database(settings.database_path)
    if cmd == "migrate":
        applied = db.migrate()
        print("Applied: " + (", ".join(applied) if applied else "nothing (up to date)"))
    elif cmd == "backup":
        db.migrate()
        print(f"Backup written to {db.backup(settings.backup_dir)}")
    elif cmd == "status":
        db.migrate()
        for version, name, at in db.cursor().execute(
            "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
        ).fetchall():
            print(f"{version:04d}  {name:<30} {at}")
    else:
        sys.exit(f"Unknown command {cmd!r}. Use migrate, backup or status.")


if __name__ == "__main__":
    main()
