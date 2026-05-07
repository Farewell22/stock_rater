# -*- coding: utf-8 -*-
"""
Stock_rater 周线定投监控数据库模块

SQLite 持久化存储周线定投监控数据，支持：
  - 定投标的池管理（增删查）
  - 监控运行记录
  - KDJ 计算结果（周线J / 日线J / 告警级别）
  - 通知发送日志

用法：
  with WeeklyInvestDB() as db:
      db.add_pool_stock("510890", "低波红利ETF")
      run_id = db.create_wi_monitor_run(pool_size, config, summary)
      db.save_wi_monitor_results(run_id, results)
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "weekly_invest.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS wi_pool_stocks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL UNIQUE,
    name        TEXT    DEFAULT '',
    tags        TEXT    DEFAULT '',
    added_at    TEXT    DEFAULT (datetime('now','localtime')),
    is_active   INTEGER DEFAULT 1,
    notes       TEXT    DEFAULT ''
);

CREATE TABLE IF NOT EXISTS wi_monitor_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date        TEXT    NOT NULL,
    run_time        TEXT    NOT NULL,
    pool_size       INTEGER NOT NULL DEFAULT 0,
    orange_count    INTEGER DEFAULT 0,
    yellow_count    INTEGER DEFAULT 0,
    blue_count      INTEGER DEFAULT 0,
    purple_count    INTEGER DEFAULT 0,
    config_json     TEXT    DEFAULT '{}',
    summary_json    TEXT    DEFAULT '{}',
    status          TEXT    DEFAULT 'success',
    error_msg       TEXT    DEFAULT '',
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS wi_monitor_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    wi_monitor_run_id   INTEGER NOT NULL,
    code                TEXT    NOT NULL,
    name                TEXT    DEFAULT '',
    close_price         REAL    DEFAULT 0.0,
    weekly_j            REAL    DEFAULT 50.0,
    daily_j             REAL    DEFAULT 50.0,
    alert_level         TEXT    DEFAULT 'none',
    weekly_j_percentile REAL    DEFAULT NULL,
    daily_j_percentile  REAL    DEFAULT NULL,
    is_triggered        INTEGER DEFAULT 0,
    FOREIGN KEY (wi_monitor_run_id) REFERENCES wi_monitor_runs(id) ON DELETE CASCADE,
    UNIQUE(wi_monitor_run_id, code)
);

CREATE TABLE IF NOT EXISTS wi_notify_log (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    wi_monitor_run_id   INTEGER NOT NULL,
    channel             TEXT    NOT NULL,
    channel_name        TEXT    DEFAULT '',
    title               TEXT    NOT NULL,
    content_summary     TEXT    DEFAULT '',
    success             INTEGER DEFAULT 0,
    sent_at             TEXT    DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (wi_monitor_run_id) REFERENCES wi_monitor_runs(id) ON DELETE CASCADE
);
"""

_TRIGGERED_SIGNALS_TABLE = """
CREATE TABLE IF NOT EXISTS wi_triggered_signals (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT    NOT NULL,
    name                TEXT    DEFAULT '',
    alert_level         TEXT    NOT NULL,
    close_price         REAL    DEFAULT 0.0,
    weekly_j            REAL    DEFAULT 50.0,
    daily_j             REAL    DEFAULT 50.0,
    weekly_j_percentile REAL    DEFAULT NULL,
    daily_j_percentile  REAL    DEFAULT NULL,
    triggered_at        TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    wi_monitor_run_id   INTEGER,
    FOREIGN KEY (wi_monitor_run_id) REFERENCES wi_monitor_runs(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_triggered_code ON wi_triggered_signals(code);
CREATE INDEX IF NOT EXISTS idx_triggered_level ON wi_triggered_signals(alert_level);
CREATE INDEX IF NOT EXISTS idx_triggered_at ON wi_triggered_signals(triggered_at DESC);
"""

_MIGRATIONS: list[str] = [
    # wi_monitor_runs: 新增蓝紫计数列
    "ALTER TABLE wi_monitor_runs ADD COLUMN blue_count INTEGER DEFAULT 0",
    "ALTER TABLE wi_monitor_runs ADD COLUMN purple_count INTEGER DEFAULT 0",
    # wi_monitor_results: 新增MA和牛熊转换字段
    "ALTER TABLE wi_monitor_results ADD COLUMN ma27_value REAL DEFAULT NULL",
    "ALTER TABLE wi_monitor_results ADD COLUMN ma47_value REAL DEFAULT NULL",
    "ALTER TABLE wi_monitor_results ADD COLUMN bull_bear_signal TEXT DEFAULT NULL",
    "ALTER TABLE wi_monitor_results ADD COLUMN bull_bear_desc TEXT DEFAULT ''",
    # wi_triggered_signals: 新增MA和牛熊转换字段
    "ALTER TABLE wi_triggered_signals ADD COLUMN ma27_value REAL DEFAULT NULL",
    "ALTER TABLE wi_triggered_signals ADD COLUMN ma47_value REAL DEFAULT NULL",
    "ALTER TABLE wi_triggered_signals ADD COLUMN bull_bear_signal TEXT DEFAULT NULL",
    # wi_monitor_results: 新增黄白线字段
    "ALTER TABLE wi_monitor_results ADD COLUMN zxdq_value REAL DEFAULT NULL",
    "ALTER TABLE wi_monitor_results ADD COLUMN zxdkx_value REAL DEFAULT NULL",
    "ALTER TABLE wi_monitor_results ADD COLUMN yellow_white_status TEXT DEFAULT ''",
    # wi_triggered_signals: 新增黄白线字段
    "ALTER TABLE wi_triggered_signals ADD COLUMN zxdq_value REAL DEFAULT NULL",
    "ALTER TABLE wi_triggered_signals ADD COLUMN zxdkx_value REAL DEFAULT NULL",
    "ALTER TABLE wi_triggered_signals ADD COLUMN yellow_white_status TEXT DEFAULT ''",
    # wi_monitor_runs: 新增灰色计数
    "ALTER TABLE wi_monitor_runs ADD COLUMN grey_count INTEGER DEFAULT 0",
]

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_wi_pool_code ON wi_pool_stocks(code);
CREATE INDEX IF NOT EXISTS idx_wi_pool_active ON wi_pool_stocks(is_active);
CREATE INDEX IF NOT EXISTS idx_wi_runs_date ON wi_monitor_runs(run_date);
CREATE INDEX IF NOT EXISTS idx_wi_results_run ON wi_monitor_results(wi_monitor_run_id);
CREATE INDEX IF NOT EXISTS idx_wi_results_code ON wi_monitor_results(code);
CREATE INDEX IF NOT EXISTS idx_wi_results_triggered ON wi_monitor_results(is_triggered);
CREATE INDEX IF NOT EXISTS idx_wi_results_alert ON wi_monitor_results(alert_level);
CREATE INDEX IF NOT EXISTS idx_wi_notify_run ON wi_notify_log(wi_monitor_run_id);
"""


class WeeklyInvestDB:
    """SQLite database manager for weekly investment monitoring."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> WeeklyInvestDB:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(_CREATE_TABLES)
        self.conn.executescript(_TRIGGERED_SIGNALS_TABLE)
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

    # ── 股票池管理 ──────────────────────────────────────

    def add_pool_stock(self, code: str, name: str = "",
                       tags: str = "", notes: str = "") -> int:
        """添加股票到池，返回 id。如已存在则更新并激活。"""
        cur = self.conn.execute(
            "INSERT INTO wi_pool_stocks (code, name, tags, notes) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET "
            "name=excluded.name, tags=excluded.tags, notes=excluded.notes, "
            "is_active=1",
            (code, name, tags, notes),
        )
        return cur.lastrowid

    def add_pool_stocks_batch(self, stocks: list[tuple[str, str]]) -> int:
        """批量添加股票。stocks: [(code, name), ...]，返回添加数量。"""
        count = 0
        for code, name in stocks:
            try:
                self.conn.execute(
                    "INSERT INTO wi_pool_stocks (code, name) VALUES (?, ?) "
                    "ON CONFLICT(code) DO UPDATE SET "
                    "name=excluded.name, is_active=1",
                    (code, name),
                )
                count += 1
            except sqlite3.Error:
                pass
        return count

    def remove_pool_stock(self, code: str) -> bool:
        """软删除（停用）股票。"""
        cur = self.conn.execute(
            "UPDATE wi_pool_stocks SET is_active = 0 WHERE code = ?", (code,)
        )
        return cur.rowcount > 0

    def list_pool_stocks(self, tag: str | None = None) -> list[dict]:
        """列出活跃的池中股票。"""
        if tag:
            rows = self.conn.execute(
                "SELECT * FROM wi_pool_stocks WHERE is_active = 1 AND tags LIKE ? "
                "ORDER BY id",
                (f"%{tag}%",),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM wi_pool_stocks WHERE is_active = 1 ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_active_pool_codes(self) -> list[str]:
        """获取所有活跃股票代码。"""
        rows = self.conn.execute(
            "SELECT code FROM wi_pool_stocks WHERE is_active = 1 ORDER BY id"
        ).fetchall()
        return [r["code"] for r in rows]

    # ── 监控运行 ──────────────────────────────────────────

    def create_wi_monitor_run(self, pool_size: int,
                              config: dict, summary: dict,
                              status: str = "success",
                              error_msg: str = "") -> int:
        """创建监控运行记录，返回 run_id。"""
        now = datetime.now()
        cur = self.conn.execute(
            "INSERT INTO wi_monitor_runs "
            "(run_date, run_time, pool_size, orange_count, yellow_count, blue_count, purple_count, grey_count, "
            "config_json, summary_json, status, error_msg) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (now.strftime("%Y-%m-%d"), now.strftime("%H:%M"),
             pool_size, summary.get("orange_count", 0),
             summary.get("yellow_count", 0),
             summary.get("blue_count", 0),
             summary.get("purple_count", 0),
             summary.get("grey_count", 0),
             json.dumps(config, ensure_ascii=False),
             json.dumps(summary, ensure_ascii=False),
             status, error_msg),
        )
        return cur.lastrowid

    def update_wi_monitor_run(self, run_id: int, **kwargs) -> None:
        """更新运行记录字段。"""
        sets = []
        params: list[Any] = []
        for key in ("orange_count", "yellow_count", "blue_count", "purple_count", "grey_count",
                     "status", "error_msg", "summary_json"):
            if key in kwargs:
                sets.append(f"{key} = ?")
                val = kwargs[key]
                if key == "summary_json" and isinstance(val, dict):
                    val = json.dumps(val, ensure_ascii=False)
                params.append(val)
        if not sets:
            return
        params.append(run_id)
        self.conn.execute(
            f"UPDATE wi_monitor_runs SET {', '.join(sets)} WHERE id = ?", params
        )

    def list_wi_monitor_runs(self, limit: int = 30) -> list[dict]:
        """列出最近的监控运行。"""
        rows = self.conn.execute(
            "SELECT * FROM wi_monitor_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["config_json"] = json.loads(d.get("config_json", "{}"))
            d["summary_json"] = json.loads(d.get("summary_json", "{}"))
            result.append(d)
        return result

    def get_wi_monitor_run(self, run_id: int) -> dict | None:
        """获取单次运行详情。"""
        row = self.conn.execute(
            "SELECT * FROM wi_monitor_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["config_json"] = json.loads(d.get("config_json", "{}"))
        d["summary_json"] = json.loads(d.get("summary_json", "{}"))
        return d

    def delete_wi_monitor_run(self, run_id: int) -> bool:
        """删除一次监控运行及其关联数据（级联删除）。"""
        cur = self.conn.execute(
            "DELETE FROM wi_monitor_runs WHERE id = ?", (run_id,)
        )
        return cur.rowcount > 0

    # ── 监控结果 ──────────────────────────────────────────

    def save_wi_monitor_results(self, run_id: int, results: list[dict]) -> None:
        """批量保存监控结果。"""
        self.conn.executemany(
            "INSERT OR REPLACE INTO wi_monitor_results "
            "(wi_monitor_run_id, code, name, close_price, "
            "weekly_j, daily_j, alert_level, "
            "weekly_j_percentile, daily_j_percentile, is_triggered, "
            "ma27_value, ma47_value, bull_bear_signal, bull_bear_desc, "
            "zxdq_value, zxdkx_value, yellow_white_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(
                run_id, r["code"], r.get("name", ""),
                r.get("close_price", 0.0),
                r.get("weekly_j", 50.0), r.get("daily_j", 50.0),
                r.get("alert_level", "none"),
                r.get("weekly_j_percentile"), r.get("daily_j_percentile"),
                1 if r.get("alert_level") not in ("none", "") or r.get("bull_bear_signal") is not None else 0,
                r.get("ma27_value"),
                r.get("ma47_value"),
                r.get("bull_bear_signal"),
                r.get("bull_bear_desc", ""),
                r.get("zxdq_value"),
                r.get("zxdkx_value"),
                r.get("yellow_white_status", ""),
            ) for r in results],
        )

    def get_wi_monitor_results(self, run_id: int) -> list[dict]:
        """获取某次运行的全部结果，按告警级别排序。"""
        rows = self.conn.execute(
            "SELECT * FROM wi_monitor_results WHERE wi_monitor_run_id = ? "
            "ORDER BY CASE alert_level "
            "  WHEN 'blue' THEN 0 "
            "  WHEN 'purple' THEN 0 "
            "  WHEN 'orange' THEN 1 "
            "  WHEN 'yellow' THEN 2 "
            "  ELSE 3 END, code",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_triggered(self, run_id: int, codes: list[str]) -> None:
        """标记触发通知的股票。"""
        if not codes:
            return
        placeholders = ",".join("?" * len(codes))
        self.conn.execute(
            f"UPDATE wi_monitor_results SET is_triggered = 1 "
            f"WHERE wi_monitor_run_id = ? AND code IN ({placeholders})",
            [run_id] + codes,
        )

    def get_stock_history(self, code: str, days: int = 60) -> list[dict]:
        """获取某股票的历史监控结果。"""
        rows = self.conn.execute(
            "SELECT mr.*, mrun.run_date, mrun.run_time "
            "FROM wi_monitor_results mr "
            "JOIN wi_monitor_runs mrun ON mr.wi_monitor_run_id = mrun.id "
            "WHERE mr.code = ? "
            "ORDER BY mrun.run_date DESC LIMIT ?",
            (code, days),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_latest_results(self) -> list[dict]:
        """获取最新一次运行的所有结果。"""
        latest = self.conn.execute(
            "SELECT id FROM wi_monitor_runs WHERE status = 'success' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if latest is None:
            return []
        return self.get_wi_monitor_results(latest["id"])

    # ── 通知日志 ──────────────────────────────────────────

    def save_notify_log(self, run_id: int, channel: str,
                        channel_name: str, title: str,
                        content_summary: str, success: bool) -> None:
        """记录通知发送日志。"""
        self.conn.execute(
            "INSERT INTO wi_notify_log "
            "(wi_monitor_run_id, channel, channel_name, title, content_summary, success) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, channel, channel_name, title,
             content_summary[:200] if content_summary else "",
             1 if success else 0),
        )

    # ── 触发信号 ──────────────────────────────────────────

    def save_triggered_signals(self, run_id: int, results: list[dict]) -> int:
        """保存触发信号（orange/yellow/blue/purple/grey），返回插入数量。"""
        count = 0
        for r in results:
            if r.get("alert_level") not in ("orange", "yellow", "blue", "purple", "grey"):
                continue
            self.conn.execute(
                "INSERT INTO wi_triggered_signals "
                "(code, name, alert_level, close_price, weekly_j, daily_j, "
                "weekly_j_percentile, daily_j_percentile, wi_monitor_run_id, "
                "ma27_value, ma47_value, bull_bear_signal, "
                "zxdq_value, zxdkx_value, yellow_white_status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["code"], r.get("name", ""), r["alert_level"],
                 r.get("close_price", 0.0), r.get("weekly_j", 50.0),
                 r.get("daily_j", 50.0), r.get("weekly_j_percentile"),
                 r.get("daily_j_percentile"), run_id,
                 r.get("ma27_value"), r.get("ma47_value"),
                 r.get("bull_bear_signal"),
                 r.get("zxdq_value"), r.get("zxdkx_value"),
                 r.get("yellow_white_status", "")),
            )
            count += 1
        return count

    def list_triggered_signals(self, limit: int = 100,
                               code: str | None = None,
                               alert_level: str | None = None) -> list[dict]:
        """查询触发信号，支持按标的和告警级别筛选。"""
        sql = "SELECT * FROM wi_triggered_signals WHERE 1=1"
        params: list[Any] = []
        if code:
            sql += " AND code = ?"
            params.append(code)
        if alert_level:
            sql += " AND alert_level = ?"
            params.append(alert_level)
        sql += " ORDER BY triggered_at DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def get_triggered_stats(self) -> dict:
        """获取触发统计：各标的触发次数、各告警级别次数。"""
        by_code = self.conn.execute(
            "SELECT code, name, COUNT(*) as count "
            "FROM wi_triggered_signals GROUP BY code ORDER BY count DESC"
        ).fetchall()
        by_level = self.conn.execute(
            "SELECT alert_level, COUNT(*) as count "
            "FROM wi_triggered_signals GROUP BY alert_level"
        ).fetchall()
        return {
            "by_code": [dict(r) for r in by_code],
            "by_level": {r["alert_level"]: r["count"] for r in by_level},
        }
