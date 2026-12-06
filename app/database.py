import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.config import DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                original_name TEXT NOT NULL,
                vehicle_model TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                error_message TEXT DEFAULT '',
                upload_date TEXT NOT NULL,
                file_path TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                vehicle_model TEXT NOT NULL,
                document_name TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                section_title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                embedding_json TEXT DEFAULT '',
                FOREIGN KEY (document_id) REFERENCES documents (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(document_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_model ON chunks(vehicle_model);

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sources_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_messages(user_id);
            """
        )


def get_user_by_email(email: str) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE lower(email) = lower(?)", (email.strip(),)
        ).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def create_user(full_name: str, email: str, password_hash: str) -> dict[str, Any]:
    now = utc_now_iso()
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO users (full_name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (full_name.strip(), email.strip().lower(), password_hash, now),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def create_document(
    user_id: int,
    filename: str,
    original_name: str,
    vehicle_model: str,
    file_size: int,
    file_path: str,
) -> dict[str, Any]:
    now = utc_now_iso()
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO documents (
                user_id, filename, original_name, vehicle_model,
                file_size, status, upload_date, file_path
            ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (user_id, filename, original_name, vehicle_model, file_size, now, file_path),
        )
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return dict(row)


def update_document_status(
    document_id: int,
    status: str,
    page_count: int | None = None,
    chunk_count: int | None = None,
    error_message: str = "",
    file_size: int | None = None,
) -> None:
    with get_db() as conn:
        conn.execute(
            """
            UPDATE documents
            SET status = ?,
                page_count = COALESCE(?, page_count),
                chunk_count = COALESCE(?, chunk_count),
                file_size = COALESCE(?, file_size),
                error_message = ?
            WHERE id = ?
            """,
            (status, page_count, chunk_count, file_size, error_message, document_id),
        )


def list_documents() -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT d.*, u.full_name AS uploaded_by
            FROM documents d
            LEFT JOIN users u ON d.user_id = u.id
            ORDER BY d.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_document(document_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        return dict(row) if row else None


def delete_document_record(document_id: int) -> bool:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        return cur.rowcount > 0


def replace_document_chunks(document_id: int, chunks: list[dict[str, Any]]) -> int:
    with get_db() as conn:
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
        for ch in chunks:
            conn.execute(
                """
                INSERT INTO chunks (
                    document_id, vehicle_model, document_name,
                    page_number, section_title, content, embedding_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    ch["vehicle_model"],
                    ch["document_name"],
                    ch["page_number"],
                    ch.get("section_title", ""),
                    ch["content"],
                    json.dumps(ch["embedding"]) if ch.get("embedding") else "",
                ),
            )
        return len(chunks)


def get_indexed_chunks(vehicle_models: list[str] | None = None) -> list[dict[str, Any]]:
    with get_db() as conn:
        if vehicle_models:
            placeholders = ",".join("?" for _ in vehicle_models)
            rows = conn.execute(
                f"""
                SELECT c.*
                FROM chunks c
                JOIN documents d ON c.document_id = d.id
                WHERE d.status = 'indexed' AND lower(c.vehicle_model) IN ({placeholders})
                ORDER BY c.id ASC
                """,
                [m.lower() for m in vehicle_models],
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.*
                FROM chunks c
                JOIN documents d ON c.document_id = d.id
                WHERE d.status = 'indexed'
                ORDER BY c.id ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def get_document_chunks(document_id: int) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, page_number, section_title, content FROM chunks WHERE document_id = ? ORDER BY page_number, id",
            (document_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def add_chat_message(
    user_id: int, role: str, content: str, sources: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    now = utc_now_iso()
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO chat_messages (user_id, role, content, sources_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, role, content, json.dumps(sources or []), now),
        )
        row = conn.execute(
            "SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        result = dict(row)
        result["sources"] = json.loads(result.pop("sources_json", "[]"))
        return result


def get_chat_history(user_id: int, limit: int = 40) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM chat_messages
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
        messages = []
        for r in reversed(rows):
            item = dict(r)
            item["sources"] = json.loads(item.pop("sources_json", "[]"))
            messages.append(item)
        return messages


def clear_chat_history(user_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE user_id = ?", (user_id,))
