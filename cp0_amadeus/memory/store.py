"""SQLite WAL + FTS5 local brain store (ported from BrainStore.java for Linux/PC)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any

from cp0_amadeus.persona.loader import PersonaDoc, load_persona_bundle


IDENTITY_VERSIONS_KEEP = 20
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]+")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9_]{2,}")


def tokenize_for_fts(text: str) -> str:
    """Create space-separated ASCII tokens + CJK bigrams/trigrams for FTS5."""
    s = (text or "").strip()
    if not s:
        return ""
    tokens: list[str] = []
    tokens.extend(w.lower() for w in _ASCII_WORD_RE.findall(s))
    for run in _CJK_RUN_RE.findall(s):
        if len(run) == 1:
            tokens.append(run)
        else:
            for i in range(len(run) - 1):
                tokens.append(run[i : i + 2])
    return " ".join(tokens)


class BrainStore:
    """Thread-safe SQLite store for events, confirmed facts, identity versions, diaries & meta."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._has_fts5 = False
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            if str(self.db_path) != ":memory:":
                cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT UNIQUE NOT NULL,
                    origin TEXT NOT NULL DEFAULT 'cp0',
                    kind TEXT NOT NULL,
                    at_ms INTEGER NOT NULL,
                    role TEXT NOT NULL DEFAULT '',
                    text TEXT NOT NULL DEFAULT '',
                    zh_text TEXT NOT NULL DEFAULT '',
                    emotion TEXT NOT NULL DEFAULT 'neutral',
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_events_at ON events(at_ms);
                CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);

                CREATE TABLE IF NOT EXISTS memories (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    candidate INTEGER NOT NULL DEFAULT 0,
                    always INTEGER NOT NULL DEFAULT 1,
                    keywords_json TEXT NOT NULL DEFAULT '[]',
                    since TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS identity_doc (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    hash TEXT NOT NULL,
                    doc_json TEXT NOT NULL,
                    rev INTEGER NOT NULL DEFAULT 1,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS identity_versions (
                    rev INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash TEXT NOT NULL,
                    doc_json TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS diaries (
                    day TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS forgotten (
                    key TEXT PRIMARY KEY,
                    body_sha TEXT NOT NULL,
                    deleted_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS meta (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                );
                """
            )
            try:
                cur.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS events_fts
                    USING fts5(seq UNINDEXED, tokens, raw_text);
                    """
                )
                self._has_fts5 = True
            except sqlite3.OperationalError:
                self._has_fts5 = False
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ── Meta ─────────────────────────────────────────────────────────────────

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
            return str(row["v"]) if row else default

    def put_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                (key, value),
            )
            self._conn.commit()

    # ── Identity & Persona Snapshots ─────────────────────────────────────────

    def ensure_identity(self, lang: str = "zh") -> PersonaDoc:
        with self._lock:
            row = self._conn.execute("SELECT doc_json FROM identity_doc WHERE id = 1").fetchone()
            if row:
                try:
                    return PersonaDoc.from_dict(json.loads(row["doc_json"]))
                except Exception:
                    pass
            doc = load_persona_bundle(lang=lang)
            self.save_identity(doc, reason="init")
            return doc

    def sync_identity_language(self, lang: str) -> PersonaDoc:
        """Switch baseline persona text to `lang` while preserving user notes."""
        code = lang if lang in ("zh", "ja", "en") else "zh"
        cur = self.ensure_identity(code)
        if cur.language == code:
            return cur
        fresh = load_persona_bundle(lang=code)
        fresh.notes = list(cur.notes)
        self.save_identity(fresh, reason=f"lang:{code}")
        return fresh

    def get_identity(self) -> PersonaDoc | None:
        with self._lock:
            row = self._conn.execute("SELECT doc_json FROM identity_doc WHERE id = 1").fetchone()
            if not row:
                return None
            return PersonaDoc.from_dict(json.loads(row["doc_json"]))

    def save_identity(self, doc: PersonaDoc, reason: str = "update") -> str:
        now = int(time.time() * 1000)
        doc_json = json.dumps(doc.to_dict(), ensure_ascii=False)
        doc_hash = doc.sha256()
        with self._lock:
            old = self._conn.execute("SELECT hash, doc_json, rev FROM identity_doc WHERE id = 1").fetchone()
            if old:
                self._conn.execute(
                    "INSERT INTO identity_versions(hash, doc_json, reason, created_at) VALUES(?, ?, ?, ?)",
                    (old["hash"], old["doc_json"], reason, now),
                )
                self._conn.execute(
                    """
                    DELETE FROM identity_versions
                    WHERE rev NOT IN (
                        SELECT rev FROM identity_versions ORDER BY rev DESC LIMIT ?
                    )
                    """,
                    (IDENTITY_VERSIONS_KEEP,),
                )
                next_rev = int(old["rev"]) + 1
            else:
                next_rev = 1
            self._conn.execute(
                """
                INSERT INTO identity_doc(id, hash, doc_json, rev, updated_at)
                VALUES(1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    hash = excluded.hash,
                    doc_json = excluded.doc_json,
                    rev = excluded.rev,
                    updated_at = excluded.updated_at
                """,
                (doc_hash, doc_json, next_rev, now),
            )
            self._conn.commit()
        return doc_hash

    def list_identity_versions(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT rev, hash, reason, created_at FROM identity_versions ORDER BY rev DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def rollback_identity(self, rev: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT doc_json FROM identity_versions WHERE rev = ?", (rev,)
            ).fetchone()
            if not row:
                return False
            doc = PersonaDoc.from_dict(json.loads(row["doc_json"]))
            self.save_identity(doc, reason=f"rollback:{rev}")
            return True

    # ── Events / Transcript ──────────────────────────────────────────────────

    def append_turn(
        self,
        role: str,
        text: str,
        zh_text: str = "",
        emotion: str = "neutral",
        origin: str = "cp0",
        at_ms: int | None = None,
        meta: dict[str, Any] | None = None,
    ) -> int:
        now = int(at_ms if at_ms is not None else time.time() * 1000)
        kind = f"msg.{role}"
        meta_str = json.dumps(meta or {}, ensure_ascii=False)
        with self._lock:
            cur = self._conn.cursor()
            temp_id = f"{origin}-{now}-{role}"
            cur.execute(
                """
                INSERT INTO events(id, origin, kind, at_ms, role, text, zh_text, emotion, meta_json)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (temp_id, origin, kind, now, role, text, zh_text or text, emotion, meta_str),
            )
            seq = int(cur.lastrowid)
            real_id = f"{origin}-{seq}"
            cur.execute("UPDATE events SET id = ? WHERE seq = ?", (real_id, seq))
            if self._has_fts5:
                combined = f"{zh_text or ''} {text}".strip()
                cur.execute(
                    "INSERT INTO events_fts(seq, tokens, raw_text) VALUES(?, ?, ?)",
                    (seq, tokenize_for_fts(combined), combined),
                )
            self._conn.commit()
            return seq

    def recent_turns(self, limit: int = 12) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT seq, id, origin, kind, at_ms, role, text, zh_text, emotion, meta_json
                FROM events
                WHERE kind IN ('msg.user', 'msg.assistant')
                ORDER BY seq DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def clear_turns(self) -> int:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("DELETE FROM events WHERE kind IN ('msg.user', 'msg.assistant')")
            if self._has_fts5:
                cur.execute("DELETE FROM events_fts")
            self._conn.commit()
            return cur.rowcount

    def search_events_fts(self, query: str, limit: int = 8, exclude_seqs: set[int] | None = None) -> list[dict[str, Any]]:
        tokens = tokenize_for_fts(query).split()
        if not tokens:
            return []
        exclude = exclude_seqs or set()
        with self._lock:
            if self._has_fts5:
                match_expr = " OR ".join(f'"{t}"' for t in tokens[:10])
                try:
                    rows = self._conn.execute(
                        """
                        SELECT e.seq, e.at_ms, e.role, e.text, e.zh_text, e.emotion, bm25(events_fts) AS rank
                        FROM events_fts f
                        JOIN events e ON e.seq = f.seq
                        WHERE events_fts MATCH ?
                        ORDER BY rank ASC
                        LIMIT ?
                        """,
                        (match_expr, limit * 3),
                    ).fetchall()
                    out = [dict(r) for r in rows if int(r["seq"]) not in exclude]
                    return out[:limit]
                except sqlite3.OperationalError:
                    pass
            # Fallback LIKE scan
            rows = self._conn.execute(
                "SELECT seq, at_ms, role, text, zh_text, emotion FROM events ORDER BY seq DESC LIMIT 400"
            ).fetchall()
            scored: list[tuple[int, dict[str, Any]]] = []
            for r in rows:
                if int(r["seq"]) in exclude:
                    continue
                hay = f"{r['zh_text']} {r['text']}".lower()
                hits = sum(1 for t in tokens if t in hay)
                if hits > 0:
                    scored.append((hits, dict(r)))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [item[1] for item in scored[:limit]]

    # ── Confirmed Long-Term Facts (memories) ─────────────────────────────────

    def put_fact(
        self,
        key: str,
        value: str,
        *,
        candidate: bool = False,
        always: bool = True,
        keywords: list[str] | None = None,
        since: str = "",
        at_ms: int | None = None,
    ) -> bool:
        now = int(at_ms if at_ms is not None else time.time() * 1000)
        body_sha = hashlib.sha256(value.strip().encode("utf-8")).hexdigest()
        with self._lock:
            tomb = self._conn.execute(
                "SELECT 1 FROM forgotten WHERE key = ? OR body_sha = ?", (key, body_sha)
            ).fetchone()
            if tomb:
                return False
            self._conn.execute(
                """
                INSERT INTO memories(key, value, updated_at, candidate, always, keywords_json, since)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at,
                    candidate = excluded.candidate,
                    always = excluded.always,
                    keywords_json = excluded.keywords_json,
                    since = excluded.since
                """,
                (
                    key,
                    value.strip(),
                    now,
                    1 if candidate else 0,
                    1 if always else 0,
                    json.dumps(keywords or [], ensure_ascii=False),
                    since.strip(),
                ),
            )
            self._conn.commit()
            return True

    def list_facts(self, include_candidates: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT key, value, updated_at, candidate, always, keywords_json, since FROM memories"
            if not include_candidates:
                sql += " WHERE candidate = 0"
            sql += " ORDER BY updated_at DESC"
            rows = self._conn.execute(sql).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                try:
                    d["keywords"] = json.loads(d.pop("keywords_json") or "[]")
                except Exception:
                    d["keywords"] = []
                d["candidate"] = bool(d["candidate"])
                d["always"] = bool(d["always"])
                out.append(d)
            return out

    def forget_fact(self, key: str) -> bool:
        now = int(time.time() * 1000)
        with self._lock:
            row = self._conn.execute("SELECT value FROM memories WHERE key = ?", (key,)).fetchone()
            if not row:
                return False
            sha = hashlib.sha256(str(row["value"]).strip().encode("utf-8")).hexdigest()
            self._conn.execute("DELETE FROM memories WHERE key = ?", (key,))
            self._conn.execute(
                """
                INSERT INTO forgotten(key, body_sha, deleted_at)
                VALUES(?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET body_sha = excluded.body_sha, deleted_at = excluded.deleted_at
                """,
                (key, sha, now),
            )
            self._conn.commit()
            return True

    # ── Diaries ──────────────────────────────────────────────────────────────

    def put_diary(self, day: str, content: str, at_ms: int | None = None) -> None:
        now = int(at_ms if at_ms is not None else time.time() * 1000)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO diaries(day, content, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(day) DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at
                """,
                (day, content.strip(), now),
            )
            self._conn.commit()

    def get_diary(self, day: str) -> str:
        with self._lock:
            row = self._conn.execute("SELECT content FROM diaries WHERE day = ?", (day,)).fetchone()
            return str(row["content"]) if row else ""

    def list_diaries(self, limit: int = 21) -> list[tuple[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT day, content FROM diaries ORDER BY day DESC LIMIT ?", (limit,)
            ).fetchall()
            return [(str(r["day"]), str(r["content"])) for r in rows]

    def stats(self) -> dict[str, int]:
        with self._lock:
            turns = self._conn.execute(
                "SELECT COUNT(*) AS c FROM events WHERE kind IN ('msg.user', 'msg.assistant')"
            ).fetchone()["c"]
            facts = self._conn.execute("SELECT COUNT(*) AS c FROM memories WHERE candidate = 0").fetchone()["c"]
            diaries = self._conn.execute("SELECT COUNT(*) AS c FROM diaries").fetchone()["c"]
            return {"turns": int(turns), "facts": int(facts), "diaries": int(diaries)}
