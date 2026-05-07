# -*- coding: utf-8 -*-
"""
LLM多轮对话数据库模块

SQLite 持久化存储聊天会话和消息，支持：
  - 会话创建、查询、重命名、删除
  - 消息存储和检索
  - Token消耗统计
  - 会话归档管理

用法：
  with LLMChatDB() as db:
      session_id = db.create_session("新对话", "general")
      db.add_message(session_id, "user", "你好")
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "llm_chat.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS chat_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL DEFAULT '新对话',
    persona_key     TEXT NOT NULL DEFAULT 'general',
    llm_provider    TEXT DEFAULT '',
    llm_model       TEXT DEFAULT '',
    total_messages  INTEGER DEFAULT 0,
    prompt_tokens   INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_cost_usd  REAL DEFAULT 0.0,
    is_archived     INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    updated_at      TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    data_ref        TEXT DEFAULT '',
    prompt_tokens   INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_cost_usd  REAL DEFAULT 0.0,
    reasoning_content TEXT DEFAULT '',
    created_at      TEXT DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
);
"""

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_chat_sessions_updated ON chat_sessions(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_archived ON chat_sessions(is_archived);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, id);
"""

_MIGRATIONS: list[str] = []


class LLMChatDB:
    """LLM多轮对话 SQLite 数据库管理器。"""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> LLMChatDB:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(_CREATE_TABLES)
        self.conn.executescript(_CREATE_INDEXES)
        for sql in _MIGRATIONS:
            try:
                self.conn.execute(sql)
            except sqlite3.OperationalError:
                pass
        self.conn.commit()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self.conn:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
            self.conn.close()
            self.conn = None

    # ── 会话管理 ──────────────────────────────────────────────

    def create_session(self, title: str, persona_key: str) -> int | None:
        """创建新会话。返回 session_id，失败返回 None。"""
        try:
            cur = self.conn.execute(
                "INSERT INTO chat_sessions (title, persona_key) VALUES (?, ?)",
                (title, persona_key),
            )
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def get_session(self, session_id: int) -> dict | None:
        """获取会话详情。"""
        cur = self.conn.execute(
            "SELECT * FROM chat_sessions WHERE id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        if row:
            return dict(row)
        return None

    def list_sessions(
        self,
        include_archived: bool = False,
        limit: int = 50,
    ) -> list[dict]:
        """列出会话，按更新时间倒序。"""
        sql = "SELECT * FROM chat_sessions WHERE 1=1"
        params: list[Any] = []
        if not include_archived:
            sql += " AND is_archived = 0"
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        cur = self.conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    def rename_session(self, session_id: int, title: str) -> bool:
        """重命名会话。返回是否成功。"""
        cur = self.conn.execute(
            "UPDATE chat_sessions SET title = ?, updated_at = datetime('now','localtime') "
            "WHERE id = ?",
            (title, session_id),
        )
        return cur.rowcount > 0

    def update_session_persona(self, session_id: int, persona_key: str) -> bool:
        """更新会话人设。返回是否成功。"""
        cur = self.conn.execute(
            "UPDATE chat_sessions SET persona_key = ?, updated_at = datetime('now','localtime') "
            "WHERE id = ?",
            (persona_key, session_id),
        )
        return cur.rowcount > 0

    def delete_session(self, session_id: int) -> bool:
        """删除会话及所有消息。返回是否成功。"""
        cur = self.conn.execute(
            "DELETE FROM chat_sessions WHERE id = ?",
            (session_id,),
        )
        return cur.rowcount > 0

    def archive_session(self, session_id: int) -> bool:
        """归档会话。返回是否成功。"""
        cur = self.conn.execute(
            "UPDATE chat_sessions SET is_archived = 1, updated_at = datetime('now','localtime') "
            "WHERE id = ?",
            (session_id,),
        )
        return cur.rowcount > 0

    def unarchive_session(self, session_id: int) -> bool:
        """取消归档会话。返回是否成功。"""
        cur = self.conn.execute(
            "UPDATE chat_sessions SET is_archived = 0, updated_at = datetime('now','localtime') "
            "WHERE id = ?",
            (session_id,),
        )
        return cur.rowcount > 0

    # ── 消息管理 ──────────────────────────────────────────────

    def add_message(
        self,
        session_id: int,
        role: str,
        content: str,
        data_ref: str = "",
        usage: dict[str, Any] | None = None,
        reasoning_content: str = "",
    ) -> int | None:
        """添加消息。返回 message_id，失败返回 None。"""
        prompt_tokens = usage.get("prompt_tokens", 0) if usage else 0
        completion_tokens = usage.get("completion_tokens", 0) if usage else 0
        cost = usage.get("total_cost_usd", 0.0) if usage else 0.0

        try:
            cur = self.conn.execute(
                "INSERT INTO chat_messages "
                "(session_id, role, content, data_ref, prompt_tokens, "
                "completion_tokens, total_cost_usd, reasoning_content) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, role, content, data_ref, prompt_tokens,
                 completion_tokens, cost, reasoning_content),
            )
            # 更新会话统计
            self._update_session_stats_incremental(
                session_id, prompt_tokens, completion_tokens, cost
            )
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def get_messages(self, session_id: int, limit: int | None = None) -> list[dict]:
        """获取会话的所有消息，按ID升序。"""
        sql = "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id"
        params: list[Any] = [session_id]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        cur = self.conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    def delete_message(self, message_id: int) -> bool:
        """删除单条消息。返回是否成功。"""
        cur = self.conn.execute(
            "DELETE FROM chat_messages WHERE id = ?",
            (message_id,),
        )
        return cur.rowcount > 0

    # ── 统计管理 ──────────────────────────────────────────────

    def update_session_stats(self, session_id: int) -> None:
        """重新计算会话的统计数据（消息数、Token、成本）。"""
        # 计算消息数
        cur = self.conn.execute(
            "SELECT COUNT(*) as cnt FROM chat_messages WHERE session_id = ?",
            (session_id,),
        )
        total_messages = cur.fetchone()["cnt"]

        # 计算Token统计
        cur = self.conn.execute(
            "SELECT "
            "SUM(prompt_tokens) as pt, "
            "SUM(completion_tokens) as ct, "
            "SUM(total_cost_usd) as cost "
            "FROM chat_messages WHERE session_id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        prompt_tokens = row["pt"] or 0
        completion_tokens = row["ct"] or 0
        total_cost = row["cost"] or 0.0

        # 更新会话
        self.conn.execute(
            "UPDATE chat_sessions SET "
            "total_messages = ?, "
            "prompt_tokens = ?, "
            "completion_tokens = ?, "
            "total_cost_usd = ?, "
            "updated_at = datetime('now','localtime') "
            "WHERE id = ?",
            (total_messages, prompt_tokens, completion_tokens, total_cost, session_id),
        )

    def get_session_cost(self, session_id: int) -> dict[str, Any]:
        """获取会话的Token消耗统计。"""
        session = self.get_session(session_id)
        if not session:
            return {}
        return {
            "total_messages": session.get("total_messages", 0),
            "prompt_tokens": session.get("prompt_tokens", 0),
            "completion_tokens": session.get("completion_tokens", 0),
            "total_tokens": session.get("prompt_tokens", 0) + session.get("completion_tokens", 0),
            "total_cost_usd": session.get("total_cost_usd", 0.0),
        }

    def get_total_cost(self) -> dict[str, Any]:
        """获取所有会话的聚合统计。"""
        cur = self.conn.execute(
            "SELECT "
            "COUNT(*) as sessions, "
            "SUM(total_messages) as messages, "
            "SUM(prompt_tokens) as pt, "
            "SUM(completion_tokens) as ct, "
            "SUM(total_cost_usd) as cost "
            "FROM chat_sessions WHERE is_archived = 0"
        )
        row = cur.fetchone()
        return {
            "total_sessions": row["sessions"] or 0,
            "total_messages": row["messages"] or 0,
            "total_prompt_tokens": row["pt"] or 0,
            "total_completion_tokens": row["ct"] or 0,
            "total_tokens": (row["pt"] or 0) + (row["ct"] or 0),
            "total_cost_usd": row["cost"] or 0.0,
        }

    # ── 私有方法 ────────────────────────────────────────────────

    def _update_session_stats_incremental(
        self,
        session_id: int,
        prompt_tokens: int,
        completion_tokens: int,
        cost: float,
    ) -> None:
        """增量更新会话统计（添加消息时调用）。"""
        self.conn.execute(
            "UPDATE chat_sessions SET "
            "total_messages = total_messages + 1, "
            "prompt_tokens = prompt_tokens + ?, "
            "completion_tokens = completion_tokens + ?, "
            "total_cost_usd = total_cost_usd + ?, "
            "updated_at = datetime('now','localtime') "
            "WHERE id = ?",
            (prompt_tokens, completion_tokens, cost, session_id),
        )
