"""DocuVault - Document Management System backend (Flask + MySQL).

Run:
    python init_db.py   # once, creates the database in XAMPP MySQL
    python app.py       # starts the web app on http://127.0.0.1:5000
"""

import os
import re
import uuid
from datetime import timezone
from pathlib import Path

import pymysql
from flask import Flask, jsonify, render_template, request, send_file

from db import BASE_DIR, close_db, get_db

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MAX_UPLOAD_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "25")))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
STORAGE_QUOTA_MB = max(1, int(os.getenv("STORAGE_QUOTA_MB", "1024")))
STORAGE_QUOTA_BYTES = STORAGE_QUOTA_MB * 1024 * 1024

_storage_env = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "storage" / "uploads")))
STORAGE_DIR = _storage_env if _storage_env.is_absolute() else (BASE_DIR / _storage_env).resolve()
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

MAX_TITLE = 200
MAX_DESCRIPTION = 2000
MAX_TAGS = 255

MIME_BY_EXT = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "csv": "text/csv",
    "md": "text/markdown",
    "rtf": "application/rtf",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "zip": "application/zip",
}

TYPE_GROUPS = {
    "pdf": ("pdf",),
    "word": ("doc", "docx", "odt", "rtf"),
    "sheet": ("xls", "xlsx", "ods", "csv"),
    "slides": ("ppt", "pptx", "odp"),
    "image": ("jpg", "jpeg", "png", "gif", "webp"),
    "text": ("txt", "md"),
    "archive": ("zip",),
}

ALLOWED_EXTENSIONS = frozenset(MIME_BY_EXT)
INLINE_EXTENSIONS = frozenset({"pdf", "jpg", "jpeg", "png", "gif", "webp", "txt", "csv", "md"})
SORTS = {
    "recent": "d.created_at DESC, d.id DESC",
    "oldest": "d.created_at ASC, d.id ASC",
    "name": "d.title ASC, d.id DESC",
    "size": "d.file_size DESC, d.id DESC",
}

app = Flask(__name__)
# Extra room lets multipart form fields through; the real file limit is checked in the route.
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + 2 * 1024 * 1024
app.teardown_appcontext(close_db)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def fail(message, status=400):
    return jsonify({"error": message}), status


def iso(value):
    """Format a naive MySQL DATETIME (stored as UTC) as an ISO 8601 UTC string."""
    if not value:
        return None
    return value.replace(tzinfo=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def file_kind(ext):
    for kind, extensions in TYPE_GROUPS.items():
        if ext in extensions:
            return kind
    return "other"


def format_bytes(size):
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}".replace(".0 ", " ")
        size /= 1024
    return "0 B"


def escape_like(value):
    """Escape LIKE wildcards. Use with ESCAPE '!'."""
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def parse_tags(raw):
    if raw is None:
        return []
    parts = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
    tags = []
    seen = set()
    used = 0
    for part in parts:
        if not isinstance(part, str):
            part = str(part)
        tag = " ".join(part.split())[:30].strip()
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        extra = len(tag) + (2 if tags else 0)
        if used + extra > MAX_TAGS:
            break
        tags.append(tag)
        seen.add(key)
        used += extra
    return tags


def sanitize_original_name(filename):
    name = str(filename or "").replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    if not name:
        name = "document"
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        ext = ext[:20]
        name = stem[: 255 - len(ext)] + ext
    return name


def extension_of(filename):
    if "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].strip().lower()


def clean_description(raw):
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return text


def resolve_category(db, raw):
    """Return (category_id, error_message). Empty value means no category."""
    if raw is None or raw == "" or raw == "null":
        return None, None
    if isinstance(raw, bool):
        return None, "Choose a valid category."
    try:
        category_id = int(str(raw).strip())
    except (TypeError, ValueError):
        return None, "Choose a valid category."
    if category_id <= 0:
        return None, "Choose a valid category."
    with db.cursor() as cursor:
        cursor.execute("SELECT id FROM categories WHERE id = %s", (category_id,))
        found = cursor.fetchone()
    if not found:
        return None, "The selected category no longer exists."
    return category_id, None


def log_activity(db, document_id, action, detail):
    with db.cursor() as cursor:
        cursor.execute(
            "INSERT INTO activity_log (document_id, action, detail) VALUES (%s, %s, %s)",
            (document_id, action, detail[:300]),
        )


DOCUMENT_SELECT = """
    SELECT d.id, d.title, d.description, d.category_id, d.tags,
           d.original_name, d.stored_name, d.mime_type, d.file_ext, d.file_size,
           d.is_favorite, d.is_deleted, d.deleted_at, d.created_at, d.updated_at,
           c.name AS category_name, c.color AS category_color
    FROM documents d
    LEFT JOIN categories c ON c.id = d.category_id
"""


def serialize_document(row):
    ext = (row["file_ext"] or "").lower()
    category = None
    if row.get("category_id") is not None and row.get("category_name"):
        category = {
            "id": row["category_id"],
            "name": row["category_name"],
            "color": row["category_color"],
        }
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"] or "",
        "category": category,
        "tags": [tag for tag in (row["tags"] or "").split(",") if tag],
        "original_name": row["original_name"],
        "mime_type": row["mime_type"],
        "file_ext": ext,
        "file_kind": file_kind(ext),
        "file_size": int(row["file_size"] or 0),
        "is_favorite": bool(row["is_favorite"]),
        "is_deleted": bool(row["is_deleted"]),
        "previewable": ext in INLINE_EXTENSIONS,
        "deleted_at": iso(row["deleted_at"]),
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
    }


def get_raw_document(db, doc_id):
    with db.cursor() as cursor:
        cursor.execute(DOCUMENT_SELECT + " WHERE d.id = %s", (doc_id,))
        return cursor.fetchone()


def storage_path(stored_name):
    """Return a safe path inside STORAGE_DIR, or None for a bad name."""
    if not stored_name or Path(stored_name).name != stored_name:
        return None
    return STORAGE_DIR / stored_name


# ---------------------------------------------------------------------------
# Pages, headers and error handlers
# ---------------------------------------------------------------------------

@app.context_processor
def inject_config():
    return {
        "dms_config": {
            "max_upload_mb": MAX_UPLOAD_MB,
            "max_upload_bytes": MAX_UPLOAD_BYTES,
            "storage_quota_bytes": STORAGE_QUOTA_BYTES,
            "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
        }
    }


@app.after_request
def add_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(404)
def handle_404(_error):
    if request.path.startswith("/api/"):
        return fail("Not found.", 404)
    return "Not found.", 404


@app.errorhandler(405)
def handle_405(_error):
    return fail("This method is not allowed here.", 405)


@app.errorhandler(413)
def handle_413(_error):
    return fail(f"The file is too large. Maximum size is {MAX_UPLOAD_MB} MB.", 413)


@app.errorhandler(pymysql.err.OperationalError)
@app.errorhandler(pymysql.err.InterfaceError)
def handle_db_unavailable(error):
    app.logger.error("Database error: %s", error)
    return fail("Cannot connect to MySQL. Start MySQL in XAMPP, then run: python init_db.py", 503)


@app.errorhandler(500)
def handle_500(error):
    app.logger.error("Unhandled error: %s", error)
    return fail("Something went wrong on the server. Please try again.", 500)


@app.get("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Overview data
# ---------------------------------------------------------------------------

@app.get("/api/overview")
def api_overview():
    db = get_db()

    with db.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN is_deleted = 0 THEN 1 ELSE 0 END), 0) AS total,
                COALESCE(SUM(CASE WHEN is_deleted = 0 AND is_favorite = 1 THEN 1 ELSE 0 END), 0) AS favorites,
                COALESCE(SUM(CASE WHEN is_deleted = 1 THEN 1 ELSE 0 END), 0) AS trash,
                COALESCE(SUM(CASE WHEN is_deleted = 0 AND created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY) THEN 1 ELSE 0 END), 0) AS recent,
                COALESCE(SUM(file_size), 0) AS used_bytes
            FROM documents
            """
        )
        totals = cursor.fetchone()

        cursor.execute(
            """
            SELECT c.id, c.name, c.color,
                   (SELECT COUNT(*) FROM documents d
                     WHERE d.category_id = c.id AND d.is_deleted = 0) AS document_count,
                   COALESCE(SUM(d.file_size), 0) AS size_bytes
            FROM categories c
            LEFT JOIN documents d ON d.category_id = c.id
            GROUP BY c.id, c.name, c.color
            ORDER BY c.id
            """
        )
        categories = [
            {
                "id": row["id"],
                "name": row["name"],
                "color": row["color"],
                "document_count": int(row["document_count"] or 0),
                "size_bytes": int(row["size_bytes"] or 0),
            }
            for row in cursor.fetchall()
        ]

        cursor.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN is_deleted = 0 THEN 1 ELSE 0 END), 0) AS document_count,
                   COALESCE(SUM(file_size), 0) AS size_bytes
            FROM documents
            WHERE category_id IS NULL
            """
        )
        uncategorized = cursor.fetchone()

        cursor.execute(
            """
            SELECT id, document_id, action, detail, created_at
            FROM activity_log
            ORDER BY created_at DESC, id DESC
            LIMIT 6
            """
        )
        activity = [
            {
                "id": row["id"],
                "document_id": row["document_id"],
                "action": row["action"],
                "detail": row["detail"],
                "created_at": iso(row["created_at"]),
            }
            for row in cursor.fetchall()
        ]

    return jsonify(
        {
            "counts": {
                "total": int(totals["total"] or 0),
                "favorites": int(totals["favorites"] or 0),
                "trash": int(totals["trash"] or 0),
                "recent": int(totals["recent"] or 0),
            },
            "storage": {
                "used_bytes": int(totals["used_bytes"] or 0),
                "quota_bytes": STORAGE_QUOTA_BYTES,
            },
            "categories": categories,
            "uncategorized": {
                "document_count": int(uncategorized["document_count"] or 0),
                "size_bytes": int(uncategorized["size_bytes"] or 0),
            },
            "activity": activity,
            "limits": {"max_upload_mb": MAX_UPLOAD_MB},
        }
    )


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

@app.get("/api/documents")
def api_list_documents():
    db = get_db()

    view = request.args.get("view", "all")
    if view not in {"all", "recent", "favorites", "trash"}:
        view = "all"

    where = []
    params = []

    if view == "trash":
        where.append("d.is_deleted = 1")
    else:
        where.append("d.is_deleted = 0")
        if view == "favorites":
            where.append("d.is_favorite = 1")
        elif view == "recent":
            where.append("d.created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)")

    search = (request.args.get("search") or "").strip()[:100]
    if search:
        like = f"%{escape_like(search)}%"
        where.append(
            "(d.title LIKE %s ESCAPE '!' OR COALESCE(d.description, '') LIKE %s ESCAPE '!' "
            "OR d.original_name LIKE %s ESCAPE '!' OR d.tags LIKE %s ESCAPE '!')"
        )
        params.extend([like, like, like, like])

    category = (request.args.get("category") or "all").strip()
    if category not in ("", "all"):
        if category == "uncategorized":
            where.append("d.category_id IS NULL")
        else:
            try:
                category_id = int(category)
            except ValueError:
                return fail("Choose a valid category filter.")
            where.append("d.category_id = %s")
            params.append(category_id)

    type_key = (request.args.get("type") or "all").strip().lower()
    if type_key not in ("", "all"):
        extensions = TYPE_GROUPS.get(type_key)
        if not extensions:
            return fail("Choose a valid file type filter.")
        placeholders = ", ".join(["%s"] * len(extensions))
        where.append(f"d.file_ext IN ({placeholders})")
        params.extend(extensions)

    sort = (request.args.get("sort") or "recent").strip().lower()
    if view == "trash":
        order_by = "d.deleted_at DESC, d.id DESC"
    else:
        order_by = SORTS.get(sort, SORTS["recent"])

    sql = DOCUMENT_SELECT + " WHERE " + " AND ".join(where) + " ORDER BY " + order_by + " LIMIT 500"
    with db.cursor() as cursor:
        cursor.execute(sql, params)
        documents = [serialize_document(row) for row in cursor.fetchall()]

    return jsonify({"documents": documents, "total": len(documents)})


@app.post("/api/documents")
def api_upload_document():
    db = get_db()

    file = request.files.get("file")
    if file is None or not file.filename:
        return fail("Choose a file to upload.")

    original_name = sanitize_original_name(file.filename)
    ext = extension_of(original_name)
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        return fail(f"This file type is not allowed. Allowed types: {allowed}.")

    try:
        file.stream.seek(0, os.SEEK_END)
        size = int(file.stream.tell())
        file.stream.seek(0)
    except (AttributeError, OSError):
        return fail("The file could not be read. Please choose it again.")

    if size <= 0:
        return fail("The selected file is empty.")
    if size > MAX_UPLOAD_BYTES:
        return fail(f"The file is too large. Maximum size is {MAX_UPLOAD_MB} MB.", 413)

    title = " ".join(str(request.form.get("title") or "").split())
    if not title:
        title = os.path.splitext(original_name)[0].strip() or "Untitled document"
    if len(title) > MAX_TITLE:
        return fail(f"The title must be {MAX_TITLE} characters or fewer.")

    description = clean_description(request.form.get("description"))
    if len(description) > MAX_DESCRIPTION:
        return fail(f"The description must be {MAX_DESCRIPTION} characters or fewer.")

    tags = parse_tags(request.form.get("tags"))
    category_id, error = resolve_category(db, request.form.get("category_id"))
    if error:
        return fail(error)

    with db.cursor() as cursor:
        cursor.execute("SELECT COALESCE(SUM(file_size), 0) AS used FROM documents")
        used_bytes = int(cursor.fetchone()["used"] or 0)
    if used_bytes + size > STORAGE_QUOTA_BYTES:
        remaining = max(0, STORAGE_QUOTA_BYTES - used_bytes)
        return fail(
            f"Not enough storage space. {format_bytes(remaining)} is free in the "
            f"{STORAGE_QUOTA_MB} MB quota. Empty the trash or raise STORAGE_QUOTA_MB."
        )

    stored_name = f"{uuid.uuid4().hex}.{ext}"
    destination = STORAGE_DIR / stored_name
    try:
        file.save(destination)
    except OSError:
        app.logger.exception("Could not save uploaded file")
        return fail("The file could not be saved on the server.", 500)

    try:
        with db.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO documents
                    (title, description, category_id, tags, original_name,
                     stored_name, mime_type, file_ext, file_size)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    title,
                    description or None,
                    category_id,
                    ",".join(tags),
                    original_name,
                    stored_name,
                    MIME_BY_EXT.get(ext, "application/octet-stream"),
                    ext,
                    size,
                ),
            )
            document_id = cursor.lastrowid
            log_activity(db, document_id, "uploaded", f'Uploaded "{title}"')
            row = get_raw_document(db, document_id)
        db.commit()
    except Exception:
        db.rollback()
        try:
            destination.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return jsonify({"document": serialize_document(row)}), 201


@app.patch("/api/documents/<int:doc_id>")
def api_update_document(doc_id):
    db = get_db()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return fail("Send the document details as JSON.")

    row = get_raw_document(db, doc_id)
    if not row:
        return fail("Document not found.", 404)
    if row["is_deleted"]:
        return fail("Restore this document before you edit it.", 409)

    updates = []
    params = []

    if "title" in data:
        if not isinstance(data["title"], str):
            return fail("Title must be text.")
        title = " ".join(data["title"].split())
        if not title:
            return fail("Title is required.")
        if len(title) > MAX_TITLE:
            return fail(f"The title must be {MAX_TITLE} characters or fewer.")
        updates.append("title = %s")
        params.append(title)
    else:
        title = row["title"]

    if "description" in data:
        if data["description"] is not None and not isinstance(data["description"], str):
            return fail("Description must be text.")
        description = clean_description(data["description"])
        if len(description) > MAX_DESCRIPTION:
            return fail(f"The description must be {MAX_DESCRIPTION} characters or fewer.")
        updates.append("description = %s")
        params.append(description or None)

    if "tags" in data:
        updates.append("tags = %s")
        params.append(",".join(parse_tags(data["tags"])))

    if "category_id" in data:
        category_id, error = resolve_category(db, data["category_id"])
        if error:
            return fail(error)
        updates.append("category_id = %s")
        params.append(category_id)

    if not updates:
        return jsonify({"document": serialize_document(row)})

    updates.append("updated_at = NOW()")
    params.append(doc_id)

    with db.cursor() as cursor:
        cursor.execute("UPDATE documents SET " + ", ".join(updates) + " WHERE id = %s", params)
        log_activity(db, doc_id, "updated", f'Updated details for "{title}"')
        updated = get_raw_document(db, doc_id)
    db.commit()

    return jsonify({"document": serialize_document(updated)})


@app.post("/api/documents/<int:doc_id>/favorite")
def api_toggle_favorite(doc_id):
    db = get_db()
    row = get_raw_document(db, doc_id)
    if not row:
        return fail("Document not found.", 404)
    if row["is_deleted"]:
        return fail("Restore this document before you add it to favorites.", 409)

    new_value = 0 if row["is_favorite"] else 1
    with db.cursor() as cursor:
        cursor.execute("UPDATE documents SET is_favorite = %s WHERE id = %s", (new_value, doc_id))
        updated = get_raw_document(db, doc_id)
    db.commit()

    return jsonify({"is_favorite": bool(new_value), "document": serialize_document(updated)})


@app.delete("/api/documents/<int:doc_id>")
def api_trash_document(doc_id):
    db = get_db()
    row = get_raw_document(db, doc_id)
    if not row:
        return fail("Document not found.", 404)
    if row["is_deleted"]:
        return fail("This document is already in the trash.", 409)

    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE documents SET is_deleted = 1, deleted_at = NOW(), updated_at = NOW() WHERE id = %s",
            (doc_id,),
        )
        log_activity(db, doc_id, "trashed", f'Moved "{row["title"]}" to trash')
    db.commit()

    return jsonify({"message": "Document moved to trash."})


@app.post("/api/documents/<int:doc_id>/restore")
def api_restore_document(doc_id):
    db = get_db()
    row = get_raw_document(db, doc_id)
    if not row:
        return fail("Document not found.", 404)
    if not row["is_deleted"]:
        return fail("This document is not in the trash.", 409)

    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE documents SET is_deleted = 0, deleted_at = NULL, updated_at = NOW() WHERE id = %s",
            (doc_id,),
        )
        log_activity(db, doc_id, "restored", f'Restored "{row["title"]}"')
        updated = get_raw_document(db, doc_id)
    db.commit()

    return jsonify({"message": "Document restored.", "document": serialize_document(updated)})


@app.delete("/api/documents/<int:doc_id>/permanent")
def api_delete_document_permanently(doc_id):
    db = get_db()
    row = get_raw_document(db, doc_id)
    if not row:
        return fail("Document not found.", 404)
    if not row["is_deleted"]:
        return fail("Move the document to trash before you delete it permanently.", 409)

    path = storage_path(row["stored_name"])
    title = row["title"]
    try:
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM documents WHERE id = %s", (doc_id,))
            log_activity(db, None, "deleted_forever", f'Permanently deleted "{title}"')
        db.commit()
    except Exception:
        db.rollback()
        raise

    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            app.logger.warning("Could not delete stored file %s", path)

    return jsonify({"message": "Document deleted permanently."})


@app.get("/api/documents/<int:doc_id>/download")
def api_download_document(doc_id):
    db = get_db()
    row = get_raw_document(db, doc_id)
    if not row:
        return fail("Document not found.", 404)

    path = storage_path(row["stored_name"])
    if path is None or not path.is_file():
        return fail("The file is missing from storage.", 404)

    ext = (row["file_ext"] or "").lower()
    wants_inline = request.args.get("inline") in ("1", "true", "yes")
    inline = wants_inline and ext in INLINE_EXTENSIONS
    mimetype = MIME_BY_EXT.get(ext, "application/octet-stream")

    return send_file(
        path,
        mimetype=mimetype,
        as_attachment=not inline,
        download_name=row["original_name"],
        conditional=True,
        max_age=0,
    )


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

@app.post("/api/categories")
def api_create_category():
    db = get_db()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return fail("Send the category as JSON.")

    name = " ".join(str(data.get("name") or "").split())
    if len(name) < 2 or len(name) > 40:
        return fail("Category name must be between 2 and 40 characters.")

    color = str(data.get("color") or "#4f6ef7").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        return fail("Choose a valid color.")

    try:
        with db.cursor() as cursor:
            cursor.execute("INSERT INTO categories (name, color) VALUES (%s, %s)", (name, color))
            category_id = cursor.lastrowid
        db.commit()
    except pymysql.err.IntegrityError:
        db.rollback()
        return fail("A category with this name already exists.", 409)

    return (
        jsonify(
            {
                "category": {
                    "id": category_id,
                    "name": name,
                    "color": color,
                    "document_count": 0,
                    "size_bytes": 0,
                }
            }
        ),
        201,
    )


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
        threaded=True,
    )
