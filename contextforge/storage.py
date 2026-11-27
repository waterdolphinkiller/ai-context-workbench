"""Local-first SQLite (WAL) + Normalized Blocks + Incremental FTS5 Storage Engine (v2.0)."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from contextforge.models import (
    ContentBlock,
    ContextChunk,
    ContextTestCase,
    Project,
    ProjectVersion,
    SourceRecord,
    utc_now_iso,
)


class WorkbenchStore:
    """High-throughput local SQLite (WAL) + FTS5 storage with normalized blocks and incremental chunk updates."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA busy_timeout = 5000;")
        self._conn.execute("PRAGMA cache_size = -16000;")
        self._conn.execute("PRAGMA temp_store = MEMORY;")
        if self.db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                target_profile TEXT DEFAULT 'claude-sonnet-5.5',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                active_version INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS sources (
                source_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                source_type TEXT NOT NULL,
                title TEXT NOT NULL,
                original_uri TEXT DEFAULT '',
                status TEXT DEFAULT 'parsed',
                enabled INTEGER DEFAULT 1,
                locked INTEGER DEFAULT 0,
                priority INTEGER DEFAULT 5,
                tags_json TEXT DEFAULT '[]',
                parser_used TEXT DEFAULT 'native',
                parser_version TEXT DEFAULT '1.0.0',
                content_hash TEXT DEFAULT '',
                source_updated_at TEXT DEFAULT 'Unknown',
                fetched_at TEXT NOT NULL,
                page_count INTEGER,
                token_count INTEGER DEFAULT 0,
                block_count INTEGER DEFAULT 0,
                warnings_json TEXT DEFAULT '[]',
                metadata_json TEXT DEFAULT '{}',
                FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sources_project ON sources(project_id, enabled);

            CREATE TABLE IF NOT EXISTS blocks (
                block_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                block_order INTEGER NOT NULL,
                block_type TEXT NOT NULL,
                text TEXT NOT NULL,
                level INTEGER,
                language TEXT,
                table_rows_json TEXT,
                metadata_json TEXT DEFAULT '{}',
                provenance_json TEXT NOT NULL,
                token_estimate INTEGER DEFAULT 0,
                FOREIGN KEY (source_id) REFERENCES sources(source_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_blocks_source ON blocks(source_id, block_order);
            CREATE INDEX IF NOT EXISTS idx_blocks_project ON blocks(project_id);

            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                source_id TEXT NOT NULL,
                source_title TEXT NOT NULL,
                source_type TEXT NOT NULL,
                heading_path_json TEXT DEFAULT '[]',
                text TEXT NOT NULL,
                token_count INTEGER DEFAULT 0,
                block_ids_json TEXT DEFAULT '[]',
                provenance_json TEXT NOT NULL,
                content_hash TEXT DEFAULT '',
                is_summary_layer INTEGER DEFAULT 0,
                dedup_sources_json TEXT DEFAULT '[]',
                FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_project ON chunks(project_id, chunk_index);
            CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source_id);

            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED,
                project_id UNINDEXED,
                source_id UNINDEXED,
                source_title,
                heading_path,
                text
            );

            CREATE TABLE IF NOT EXISTS versions (
                version_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version_number INTEGER NOT NULL,
                label TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                is_active INTEGER DEFAULT 1,
                source_count INTEGER DEFAULT 0,
                chunk_count INTEGER DEFAULT 0,
                total_tokens INTEGER DEFAULT 0,
                source_hashes_json TEXT DEFAULT '{}',
                source_titles_json TEXT DEFAULT '{}',
                section_hashes_json TEXT DEFAULT '{}',
                UNIQUE(project_id, version_number),
                FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS test_cases (
                case_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                question TEXT NOT NULL,
                expected_keywords_json TEXT DEFAULT '[]',
                expected_source_id TEXT,
                expected_locator_substring TEXT,
                should_abstain INTEGER DEFAULT 0,
                FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
            );
            """
        )
        self._conn.commit()

    # ---------- Projects ----------
    def save_project(self, project: Project) -> Project:
        project.updated_at = utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO projects (project_id, name, description, target_profile, created_at, updated_at, active_version)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
                name=excluded.name,
                description=excluded.description,
                target_profile=excluded.target_profile,
                updated_at=excluded.updated_at,
                active_version=excluded.active_version
            """,
            (
                project.project_id,
                project.name,
                project.description,
                project.target_profile,
                project.created_at,
                project.updated_at,
                project.active_version,
            ),
        )
        self._conn.commit()
        return self.get_project(project.project_id) or project

    def get_project(self, project_id: str) -> Optional[Project]:
        row = self._conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
        if not row:
            return None
        stats = self._conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(token_count), 0) AS tok FROM sources WHERE project_id = ? AND enabled = 1",
            (project_id,),
        ).fetchone()
        return Project(
            project_id=row["project_id"],
            name=row["name"],
            description=row["description"],
            target_profile=row["target_profile"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            active_version=row["active_version"],
            source_count=int(stats["cnt"]),
            total_tokens=int(stats["tok"]),
        )

    def list_projects(self) -> List[Project]:
        rows = self._conn.execute("SELECT project_id FROM projects ORDER BY updated_at DESC").fetchall()
        return [p for r in rows if (p := self.get_project(r["project_id"]))]

    def delete_project(self, project_id: str) -> bool:
        self._conn.execute("DELETE FROM chunks_fts WHERE project_id = ?", (project_id,))
        cur = self._conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # ---------- Sources & Normalized Blocks ----------
    def save_source(self, source: SourceRecord, save_blocks: bool = True) -> SourceRecord:
        if save_blocks:
            source.block_count = len(source.blocks)
        self._conn.execute(
            """
            INSERT INTO sources (
                source_id, project_id, source_type, title, original_uri, status,
                enabled, locked, priority, tags_json, parser_used, parser_version,
                content_hash, source_updated_at, fetched_at, page_count, token_count,
                block_count, warnings_json, metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                title=excluded.title,
                original_uri=excluded.original_uri,
                status=excluded.status,
                enabled=excluded.enabled,
                locked=excluded.locked,
                priority=excluded.priority,
                tags_json=excluded.tags_json,
                parser_used=excluded.parser_used,
                parser_version=excluded.parser_version,
                content_hash=excluded.content_hash,
                source_updated_at=excluded.source_updated_at,
                fetched_at=excluded.fetched_at,
                page_count=excluded.page_count,
                token_count=excluded.token_count,
                block_count=excluded.block_count,
                warnings_json=excluded.warnings_json,
                metadata_json=excluded.metadata_json
            """,
            (
                source.source_id,
                source.project_id,
                source.source_type.value,
                source.title,
                source.original_uri,
                source.status,
                1 if source.enabled else 0,
                1 if source.locked else 0,
                source.priority,
                json.dumps(source.tags),
                source.parser_used,
                source.parser_version,
                source.content_hash,
                source.source_updated_at,
                source.fetched_at,
                source.page_count,
                source.token_count,
                source.block_count,
                json.dumps(source.warnings),
                json.dumps(source.metadata),
            ),
        )
        if save_blocks:
            self._conn.execute("DELETE FROM blocks WHERE source_id = ?", (source.source_id,))
            if source.blocks:
                self._conn.executemany(
                    """
                    INSERT INTO blocks (
                        block_id, project_id, source_id, block_order, block_type,
                        text, level, language, table_rows_json, metadata_json,
                        provenance_json, token_estimate
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            b.block_id,
                            source.project_id,
                            source.source_id,
                            idx,
                            b.type.value,
                            b.text,
                            b.level,
                            b.language,
                            json.dumps(b.table_rows) if b.table_rows is not None else None,
                            json.dumps(b.metadata),
                            json.dumps(b.provenance.model_dump()),
                            b.token_estimate,
                        )
                        for idx, b in enumerate(source.blocks)
                    ],
                )
        self._conn.execute("UPDATE projects SET updated_at = ? WHERE project_id = ?", (utc_now_iso(), source.project_id))
        self._conn.commit()
        return source

    def _load_blocks_for_source(self, source_id: str) -> List[ContentBlock]:
        rows = self._conn.execute(
            "SELECT * FROM blocks WHERE source_id = ? ORDER BY block_order ASC", (source_id,)
        ).fetchall()
        return [
            ContentBlock(
                block_id=r["block_id"],
                type=r["block_type"],
                text=r["text"],
                level=r["level"],
                language=r["language"],
                table_rows=json.loads(r["table_rows_json"]) if r["table_rows_json"] else None,
                metadata=json.loads(r["metadata_json"]),
                provenance=json.loads(r["provenance_json"]),
                token_estimate=int(r["token_estimate"]),
            )
            for r in rows
        ]

    def _row_to_source(self, row: sqlite3.Row, include_blocks: bool = True) -> SourceRecord:
        blocks = self._load_blocks_for_source(row["source_id"]) if include_blocks else []
        return SourceRecord(
            source_id=row["source_id"],
            project_id=row["project_id"],
            source_type=row["source_type"],
            title=row["title"],
            original_uri=row["original_uri"],
            status=row["status"],
            enabled=bool(row["enabled"]),
            locked=bool(row["locked"]),
            priority=int(row["priority"]),
            tags=json.loads(row["tags_json"]),
            parser_used=row["parser_used"],
            parser_version=row["parser_version"],
            content_hash=row["content_hash"],
            source_updated_at=row["source_updated_at"],
            fetched_at=row["fetched_at"],
            page_count=row["page_count"],
            token_count=int(row["token_count"]),
            block_count=int(row["block_count"]),
            warnings=json.loads(row["warnings_json"]),
            metadata=json.loads(row["metadata_json"]),
            blocks=blocks,
        )

    def get_source(self, source_id: str, include_blocks: bool = True) -> Optional[SourceRecord]:
        row = self._conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
        return self._row_to_source(row, include_blocks=include_blocks) if row else None

    def list_sources(self, project_id: str, include_blocks: bool = False, enabled_only: bool = False) -> List[SourceRecord]:
        q = "SELECT * FROM sources WHERE project_id = ?"
        params: List[Any] = [project_id]
        if enabled_only:
            q += " AND enabled = 1"
        q += " ORDER BY priority DESC, fetched_at DESC"
        rows = self._conn.execute(q, params).fetchall()
        return [self._row_to_source(r, include_blocks=include_blocks) for r in rows]

    def delete_source(self, source_id: str) -> bool:
        self._conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
        self._conn.execute("DELETE FROM chunks_fts WHERE source_id = ?", (source_id,))
        cur = self._conn.execute("DELETE FROM sources WHERE source_id = ?", (source_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # ---------- Incremental & Full Chunks + FTS5 ----------
    def _insert_chunks_batch(self, project_id: str, chunks: List[ContextChunk]) -> None:
        if not chunks:
            return
        self._conn.executemany(
            """
            INSERT INTO chunks (
                chunk_id, project_id, chunk_index, source_id, source_title, source_type,
                heading_path_json, text, token_count, block_ids_json, provenance_json,
                content_hash, is_summary_layer, dedup_sources_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    ch.chunk_id,
                    project_id,
                    ch.index,
                    ch.source_id,
                    ch.source_title,
                    ch.source_type.value,
                    json.dumps(ch.heading_path),
                    ch.text,
                    ch.token_count,
                    json.dumps(ch.block_ids),
                    json.dumps(ch.provenance.model_dump()),
                    ch.content_hash,
                    1 if ch.is_summary_layer else 0,
                    json.dumps(ch.dedup_sources),
                )
                for ch in chunks
            ],
        )
        self._conn.executemany(
            """
            INSERT INTO chunks_fts (chunk_id, project_id, source_id, source_title, heading_path, text)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    ch.chunk_id,
                    project_id,
                    ch.source_id,
                    ch.source_title,
                    " > ".join(ch.heading_path),
                    ch.text,
                )
                for ch in chunks
            ],
        )

    def replace_source_chunks(self, project_id: str, source_id: str, chunks: List[ContextChunk]) -> None:
        """O(chunks_of_source) incremental update — avoids full-project rebuild write amplification."""
        self._conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
        self._conn.execute("DELETE FROM chunks_fts WHERE source_id = ?", (source_id,))
        self._insert_chunks_batch(project_id, chunks)
        self._conn.commit()

    def replace_project_chunks(self, project_id: str, chunks: List[ContextChunk]) -> None:
        self._conn.execute("DELETE FROM chunks WHERE project_id = ?", (project_id,))
        self._conn.execute("DELETE FROM chunks_fts WHERE project_id = ?", (project_id,))
        self._insert_chunks_batch(project_id, chunks)
        self._conn.commit()

    def next_chunk_index(self, project_id: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(chunk_index), 0) AS mx FROM chunks WHERE project_id = ?", (project_id,)
        ).fetchone()
        return int(row["mx"]) + 1

    def _row_to_chunk(self, row: sqlite3.Row) -> ContextChunk:
        return ContextChunk(
            chunk_id=row["chunk_id"],
            index=int(row["chunk_index"]),
            source_id=row["source_id"],
            source_title=row["source_title"],
            source_type=row["source_type"],
            heading_path=json.loads(row["heading_path_json"]),
            text=row["text"],
            token_count=int(row["token_count"]),
            block_ids=json.loads(row["block_ids_json"]),
            provenance=json.loads(row["provenance_json"]),
            content_hash=row["content_hash"],
            is_summary_layer=bool(row["is_summary_layer"]),
            dedup_sources=json.loads(row["dedup_sources_json"]),
        )

    def list_chunks(self, project_id: str) -> List[ContextChunk]:
        rows = self._conn.execute(
            "SELECT * FROM chunks WHERE project_id = ? ORDER BY chunk_index ASC", (project_id,)
        ).fetchall()
        return [self._row_to_chunk(r) for r in rows]

    def get_chunk(self, chunk_id: str) -> Optional[ContextChunk]:
        row = self._conn.execute("SELECT * FROM chunks WHERE chunk_id = ?", (chunk_id,)).fetchone()
        return self._row_to_chunk(row) if row else None

    def search_chunks(self, project_id: str, query: str, limit: int = 10) -> List[ContextChunk]:
        clean_tokens = [tok.strip() for tok in query.replace('"', " ").split() if tok.strip()]
        if not clean_tokens:
            return self.list_chunks(project_id)[:limit]
        fts_query = " OR ".join(f'"{t}"' for t in clean_tokens)
        try:
            rows = self._conn.execute(
                """
                SELECT c.* FROM chunks_fts f
                JOIN chunks c ON f.chunk_id = c.chunk_id
                WHERE f.project_id = ? AND chunks_fts MATCH ?
                ORDER BY bm25(chunks_fts)
                LIMIT ?
                """,
                (project_id, fts_query, limit),
            ).fetchall()
            if rows:
                return [self._row_to_chunk(r) for r in rows]
        except sqlite3.OperationalError:
            pass
        like = f"%{query.strip()}%"
        rows = self._conn.execute(
            "SELECT * FROM chunks WHERE project_id = ? AND text LIKE ? ORDER BY chunk_index ASC LIMIT ?",
            (project_id, like, limit),
        ).fetchall()
        return [self._row_to_chunk(r) for r in rows]

    # ---------- Versions ----------
    def save_version(self, version: ProjectVersion) -> ProjectVersion:
        if version.is_active:
            self._conn.execute("UPDATE versions SET is_active = 0 WHERE project_id = ?", (version.project_id,))
            self._conn.execute(
                "UPDATE projects SET active_version = ?, updated_at = ? WHERE project_id = ?",
                (version.version_number, utc_now_iso(), version.project_id),
            )
        self._conn.execute(
            """
            INSERT INTO versions (
                version_id, project_id, version_number, label, created_at, is_active,
                source_count, chunk_count, total_tokens, source_hashes_json,
                source_titles_json, section_hashes_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version.version_id,
                version.project_id,
                version.version_number,
                version.label,
                version.created_at,
                1 if version.is_active else 0,
                version.source_count,
                version.chunk_count,
                version.total_tokens,
                json.dumps(version.source_hashes),
                json.dumps(version.source_titles),
                json.dumps(version.section_hashes),
            ),
        )
        self._conn.commit()
        return version


    def allocate_and_save_version(self, project_id: str, build_fn) -> ProjectVersion:
        """Atomically allocate next version_number under RLock and persist snapshot."""
        row = self._conn.execute(
            "SELECT COALESCE(MAX(version_number), 0) AS mx FROM versions WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        next_num = int(row["mx"]) + 1
        ver = build_fn(next_num)
        return self.save_version(ver)

    def list_versions(self, project_id: str) -> List[ProjectVersion]:
        rows = self._conn.execute(
            "SELECT * FROM versions WHERE project_id = ? ORDER BY version_number DESC", (project_id,)
        ).fetchall()
        return [
            ProjectVersion(
                version_id=r["version_id"],
                project_id=r["project_id"],
                version_number=int(r["version_number"]),
                label=r["label"],
                created_at=r["created_at"],
                is_active=bool(r["is_active"]),
                source_count=int(r["source_count"]),
                chunk_count=int(r["chunk_count"]),
                total_tokens=int(r["total_tokens"]),
                source_hashes=json.loads(r["source_hashes_json"]),
                source_titles=json.loads(r["source_titles_json"]),
                section_hashes=json.loads(r["section_hashes_json"]),
            )
            for r in rows
        ]

    def set_active_version(self, project_id: str, version_number: int) -> bool:
        exists = self._conn.execute(
            "SELECT 1 FROM versions WHERE project_id = ? AND version_number = ?",
            (project_id, version_number),
        ).fetchone()
        if not exists:
            return False
        self._conn.execute("UPDATE versions SET is_active = 0 WHERE project_id = ?", (project_id,))
        self._conn.execute(
            "UPDATE versions SET is_active = 1 WHERE project_id = ? AND version_number = ?",
            (project_id, version_number),
        )
        self._conn.execute(
            "UPDATE projects SET active_version = ?, updated_at = ? WHERE project_id = ?",
            (version_number, utc_now_iso(), project_id),
        )
        self._conn.commit()
        return True

    # ---------- Test Cases ----------
    def save_test_case(self, project_id: str, case: ContextTestCase) -> ContextTestCase:
        self._conn.execute(
            """
            INSERT INTO test_cases (
                case_id, project_id, question, expected_keywords_json,
                expected_source_id, expected_locator_substring, should_abstain
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(case_id) DO UPDATE SET
                question=excluded.question,
                expected_keywords_json=excluded.expected_keywords_json,
                expected_source_id=excluded.expected_source_id,
                expected_locator_substring=excluded.expected_locator_substring,
                should_abstain=excluded.should_abstain
            """,
            (
                case.case_id,
                project_id,
                case.question,
                json.dumps(case.expected_keywords),
                case.expected_source_id,
                case.expected_locator_substring,
                1 if case.should_abstain else 0,
            ),
        )
        self._conn.commit()
        return case

    def list_test_cases(self, project_id: str) -> List[ContextTestCase]:
        rows = self._conn.execute("SELECT * FROM test_cases WHERE project_id = ?", (project_id,)).fetchall()
        return [
            ContextTestCase(
                case_id=r["case_id"],
                question=r["question"],
                expected_keywords=json.loads(r["expected_keywords_json"]),
                expected_source_id=r["expected_source_id"],
                expected_locator_substring=r["expected_locator_substring"],
                should_abstain=bool(r["should_abstain"]),
            )
            for r in rows
        ]


def _sync_method(fn):
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper


for _attr_name, _attr_val in list(WorkbenchStore.__dict__.items()):
    if callable(_attr_val) and not _attr_name.startswith("_"):
        setattr(WorkbenchStore, _attr_name, _sync_method(_attr_val))
