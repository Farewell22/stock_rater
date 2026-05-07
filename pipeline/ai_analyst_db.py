# -*- coding: utf-8 -*-
"""
AI行情解读数据库模块

SQLite 持久化存储AI生成的分析报告，支持：
  - 报告创建和更新
  - 报告查询
  - Token消耗统计
  - 过期数据清理

用法：
  with AIAnalystDB() as db:
      report_id = db.create_report("morning", "2026-05-05")
      db.update_report_success(report_id, {...})
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "ai_analyst.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS analysis_reports (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    report_type         TEXT NOT NULL,            -- "morning" | "evening"
    report_date         TEXT NOT NULL,            -- YYYY-MM-DD
    a_snapshot_id       INTEGER,                  -- 关联A股快照ID
    us_snapshot_id      INTEGER,                  -- 关联美股快照ID
    week_snapshot_ids   TEXT DEFAULT '',           -- 本周快照ID列表(JSON array)
    llm_provider        TEXT NOT NULL,            -- "zhipu" | "openai"
    llm_model           TEXT NOT NULL,
    prompt_tokens       INTEGER DEFAULT 0,
    completion_tokens   INTEGER DEFAULT 0,
    total_cost_usd      REAL DEFAULT 0.0,
    raw_response        TEXT NOT NULL,            -- LLM原始JSON输出
    market_summary      TEXT DEFAULT '',
    sector_hot          TEXT DEFAULT '',           -- JSON array
    sector_cold         TEXT DEFAULT '',           -- JSON array
    b1_recommendations  TEXT DEFAULT '',           -- JSON array
    brick_recommendations TEXT DEFAULT '',         -- JSON array
    cn_us_diff          TEXT DEFAULT '',
    risk_warnings       TEXT DEFAULT '',           -- JSON array
    action_plan         TEXT DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'pending',
    error_msg           TEXT DEFAULT '',
    notify_sent         INTEGER DEFAULT 0,
    created_at          TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(report_type, report_date)
);
"""

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_reports_date ON analysis_reports(report_date);
CREATE INDEX IF NOT EXISTS idx_reports_type_date ON analysis_reports(report_type, report_date);
CREATE INDEX IF NOT EXISTS idx_reports_status ON analysis_reports(status);
"""

_MIGRATIONS: list[str] = [
    "ALTER TABLE analysis_reports ADD COLUMN batch_b1_recommendations TEXT DEFAULT ''",
    "ALTER TABLE analysis_reports ADD COLUMN monitor_recommendations TEXT DEFAULT ''",
]


class AIAnalystDB:
    """AI行情解读 SQLite 数据库管理器。"""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> AIAnalystDB:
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

    # ── 报告创建 ──────────────────────────────────────────

    def create_report(
        self,
        report_type: str,
        report_date: str,
        llm_provider: str,
        llm_model: str,
        a_snapshot_id: int | None = None,
        us_snapshot_id: int | None = None,
        week_snapshot_ids: list[int] | None = None,
    ) -> int | None:
        """创建一条分析报告记录。返回 report_id，如已存在返回 None。"""
        week_ids_json = json.dumps(week_snapshot_ids or [])
        try:
            cur = self.conn.execute(
                "INSERT INTO analysis_reports "
                "(report_type, report_date, llm_provider, llm_model, "
                "a_snapshot_id, us_snapshot_id, week_snapshot_ids, raw_response) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (report_type, report_date, llm_provider, llm_model,
                 a_snapshot_id, us_snapshot_id, week_ids_json, ""),
            )
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    # ── 报告更新 ──────────────────────────────────────────

    def update_report_success(
        self,
        report_id: int,
        raw_response: str,
        parsed: dict[str, Any],
        usage: dict[str, Any] | None = None,
    ) -> None:
        """更新报告为成功状态，存储解析后的结构化数据。"""
        prompt_tokens = usage.get("prompt_tokens", 0) if usage else 0
        completion_tokens = usage.get("completion_tokens", 0) if usage else 0
        total_cost = usage.get("total_cost_usd", 0.0) if usage else 0.0

        self.conn.execute(
            "UPDATE analysis_reports SET "
            "raw_response = ?, "
            "prompt_tokens = ?, "
            "completion_tokens = ?, "
            "total_cost_usd = ?, "
            "market_summary = ?, "
            "sector_hot = ?, "
            "sector_cold = ?, "
            "b1_recommendations = ?, "
            "batch_b1_recommendations = ?, "
            "monitor_recommendations = ?, "
            "brick_recommendations = ?, "
            "cn_us_diff = ?, "
            "risk_warnings = ?, "
            "action_plan = ?, "
            "status = 'success' "
            "WHERE id = ?",
            (
                raw_response,
                prompt_tokens,
                completion_tokens,
                total_cost,
                parsed.get("market_summary", ""),
                json.dumps(parsed.get("sector_hot", []), ensure_ascii=False),
                json.dumps(parsed.get("sector_cold", []), ensure_ascii=False),
                json.dumps(parsed.get("b1_recommendations", []), ensure_ascii=False),
                json.dumps(parsed.get("batch_b1_recommendations", []), ensure_ascii=False),
                json.dumps(parsed.get("monitor_recommendations", []), ensure_ascii=False),
                json.dumps(parsed.get("brick_recommendations", []), ensure_ascii=False),
                parsed.get("cn_us_diff", ""),
                json.dumps(parsed.get("risk_warnings", []), ensure_ascii=False),
                parsed.get("action_plan", ""),
                report_id,
            ),
        )

    def update_report_failed(self, report_id: int, error_msg: str) -> None:
        """更新报告为失败状态。"""
        self.conn.execute(
            "UPDATE analysis_reports SET status = 'failed', error_msg = ? WHERE id = ?",
            (error_msg, report_id),
        )

    def update_notify_sent(self, report_id: int) -> None:
        """标记通知已发送。"""
        self.conn.execute(
            "UPDATE analysis_reports SET notify_sent = 1 WHERE id = ?",
            (report_id,),
        )

    def delete_report(self, report_id: int) -> bool:
        """删除指定报告。返回是否成功。"""
        cur = self.conn.execute("DELETE FROM analysis_reports WHERE id = ?", (report_id,))
        return cur.rowcount > 0

    def delete_report_by_type_and_date(self, report_type: str, report_date: str) -> bool:
        """删除指定类型和日期的报告。返回是否成功。"""
        cur = self.conn.execute(
            "DELETE FROM analysis_reports WHERE report_type = ? AND report_date = ?",
            (report_type, report_date),
        )
        return cur.rowcount > 0

    # ── 报告查询 ──────────────────────────────────────────

    def get_report(self, report_type: str, report_date: str) -> dict | None:
        """获取指定类型的当日报告。"""
        cur = self.conn.execute(
            "SELECT * FROM analysis_reports "
            "WHERE report_type = ? AND report_date = ?",
            (report_type, report_date),
        )
        row = cur.fetchone()
        if row:
            return dict(row)
        return None

    def get_report_by_id(self, report_id: int) -> dict | None:
        """根据ID获取报告详情。"""
        cur = self.conn.execute(
            "SELECT * FROM analysis_reports WHERE id = ?",
            (report_id,),
        )
        row = cur.fetchone()
        if row:
            return dict(row)
        return None

    def get_latest_report(self, report_type: str) -> dict | None:
        """获取指定类型的最新报告。"""
        cur = self.conn.execute(
            "SELECT * FROM analysis_reports "
            "WHERE report_type = ? AND status = 'success' "
            "ORDER BY report_date DESC, created_at DESC LIMIT 1",
            (report_type,),
        )
        row = cur.fetchone()
        if row:
            return dict(row)
        return None

    def list_reports(
        self,
        report_type: str | None = None,
        limit: int = 30,
        status: str | None = None,
    ) -> list[dict]:
        """列出报告，可按类型和状态筛选。"""
        sql = "SELECT * FROM analysis_reports WHERE 1=1"
        params: list[Any] = []

        if report_type:
            sql += " AND report_type = ?"
            params.append(report_type)
        if status:
            sql += " AND status = ?"
            params.append(status)

        sql += " ORDER BY report_date DESC, created_at DESC LIMIT ?"
        params.append(limit)

        cur = self.conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    # ── 统计和清理 ────────────────────────────────────────

    def get_cost_summary(self) -> dict[str, Any]:
        """获取Token消耗和成本统计。"""
        cur = self.conn.execute(
            "SELECT "
            "COUNT(*) as total_reports, "
            "SUM(prompt_tokens) as total_prompt_tokens, "
            "SUM(completion_tokens) as total_completion_tokens, "
            "SUM(total_cost_usd) as total_cost_usd, "
            "AVG(total_cost_usd) as avg_cost_usd "
            "FROM analysis_reports WHERE status = 'success'"
        )
        row = cur.fetchone()
        return dict(row) if row else {}

    def cleanup_old(self, days: int) -> int:
        """清理指定天数之前的历史报告。返回删除数量。"""
        cur = self.conn.execute(
            "DELETE FROM analysis_reports "
            "WHERE report_date < date('now', '-' || ? || ' days')",
            (days,),
        )
        return cur.rowcount
