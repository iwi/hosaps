from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.deps import AppState, get_state, require_user
from app.db import row_as_dict, rows_as_dicts
from app.importers.letterboxd import ImportFileError, parse_export, read_upload
from app.importers.service import fail_import, persist_export, start_import

log = logging.getLogger(__name__)
router = APIRouter(tags=["imports"])


@router.post("/api/users/{user_id}/imports", status_code=201)
async def upload_import(
    user_id: int,
    files: list[UploadFile] = File(..., description="A Letterboxd export .zip, or its CSV files"),
    state: AppState = Depends(get_state),
) -> dict:
    require_user(state, user_id)
    limit = state.settings.max_upload_bytes
    uploads: list[tuple[str, bytes]] = []
    total = 0
    for f in files:
        data = await f.read(limit + 1)
        total += len(data)
        if total > limit:
            raise HTTPException(413, f"Upload exceeds {limit // (1024 * 1024)} MB")
        uploads.append((f.filename or "upload.csv", data))

    import_id = start_import(state.db, user_id, [name for name, _ in uploads])
    try:
        parsed = parse_export(read_upload(uploads, state.settings.max_unzipped_bytes))
        persist_export(state.db, user_id, import_id, parsed)
    except ImportFileError as exc:
        fail_import(state.db, import_id, str(exc))
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:
        log.exception("Import %s failed", import_id)
        fail_import(state.db, import_id, "Unexpected error while importing")
        raise HTTPException(500, "Import failed unexpectedly; nothing was changed") from exc

    if state.settings.auto_match and state.settings.tmdb_configured:
        state.matcher.start()
    return get_import(import_id, state)


@router.get("/api/users/{user_id}/imports")
def list_imports(user_id: int, state: AppState = Depends(get_state)) -> list[dict]:
    require_user(state, user_id)
    rows = rows_as_dicts(state.db.cursor().execute(
        """SELECT id, filenames, status, summary, error, started_at, finished_at
           FROM imports WHERE user_id = ? ORDER BY id DESC""",
        [user_id],
    ))
    for r in rows:
        r["summary"] = json.loads(r["summary"]) if r["summary"] else None
    return rows


@router.get("/api/imports/{import_id}")
def get_import(import_id: int, state: AppState = Depends(get_state)) -> dict:
    cur = state.db.cursor()
    imp = row_as_dict(cur.execute(
        """SELECT id, user_id, filenames, status, summary, error, started_at, finished_at
           FROM imports WHERE id = ?""",
        [import_id],
    ))
    if imp is None:
        raise HTTPException(404, "Import not found")
    imp["summary"] = json.loads(imp["summary"]) if imp["summary"] else None
    issues = rows_as_dicts(cur.execute(
        """SELECT file, row_number, severity, message, raw FROM import_issues
           WHERE import_id = ? ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id""",
        [import_id],
    ))
    for i in issues:
        i["raw"] = json.loads(i["raw"]) if i["raw"] else None
    match_counts = dict(cur.execute(
        """SELECT f.match_status, count(*) FROM watched_films w JOIN films f ON f.id = w.film_id
           WHERE w.user_id = ? AND w.last_seen_import_id = ? GROUP BY 1""",
        [imp["user_id"], import_id],
    ).fetchall())
    return {**imp, "issues": issues, "match_counts": match_counts}
