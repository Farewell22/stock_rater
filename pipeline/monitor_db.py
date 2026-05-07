# -*- coding: utf-8 -*-
"""
Stock_rater 股票池监控数据库模块

SQLite 持久化存储长期监控数据，支持：
  - 股票池管理（增删查）
  - 每日监控运行记录
  - 个股监控评分结果
  - 通知发送日志

用法：
  with MonitorDB() as db:
      db.add_pool_stock("000423", "东阿阿胶")
      run_id = db.create_monitor_run(pool_size, config, summary)
      db.save_monitor_results(run_id, results)
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "stock_monitor.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS pool_stocks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL UNIQUE,
    name        TEXT    DEFAULT '',
    tags        TEXT    DEFAULT '',
    added_at    TEXT    DEFAULT (datetime('now','localtime')),
    is_active   INTEGER DEFAULT 1,
    notes       TEXT    DEFAULT ''
);

CREATE TABLE IF NOT EXISTS monitor_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date        TEXT    NOT NULL,
    run_time        TEXT    NOT NULL,
    pool_size       INTEGER NOT NULL DEFAULT 0,
    scored_count    INTEGER DEFAULT 0,
    triggered_count INTEGER DEFAULT 0,
    config_json     TEXT    DEFAULT '{}',
    summary_json    TEXT    DEFAULT '{}',
    status          TEXT    DEFAULT 'success',
    error_msg       TEXT    DEFAULT '',
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS monitor_results (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_run_id INTEGER NOT NULL,
    code           TEXT    NOT NULL,
    close_price    REAL    DEFAULT 0.0,
    change_pct     REAL    DEFAULT 0.0,
    vol_ratio      REAL    DEFAULT 1.0,
    position_pct   REAL    DEFAULT 50.0,
    score_trend    INTEGER DEFAULT 50,
    score_weekly   INTEGER DEFAULT 50,
    score_position INTEGER DEFAULT 50,
    score_volume   INTEGER DEFAULT 50,
    score_abnormal INTEGER DEFAULT 50,
    score_rr       INTEGER DEFAULT 50,
    bonus          INTEGER DEFAULT 0,
    total          REAL    DEFAULT 0.0,
    grade          TEXT    DEFAULT 'C',
    verdict        TEXT    DEFAULT 'FAIL',
    signal_type    TEXT    DEFAULT '其他',
    signal_name    TEXT    DEFAULT '趋势疲弱',
    trend_class    TEXT    DEFAULT '震荡',
    stop_price     REAL    DEFAULT 0.0,
    target_price   REAL    DEFAULT 0.0,
    rr_ratio       REAL    DEFAULT 1.0,
    comment        TEXT    DEFAULT '',
    is_triggered   INTEGER DEFAULT 0,
    FOREIGN KEY (monitor_run_id) REFERENCES monitor_runs(id) ON DELETE CASCADE,
    UNIQUE(monitor_run_id, code)
);

CREATE TABLE IF NOT EXISTS notify_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_run_id  INTEGER NOT NULL,
    channel         TEXT    NOT NULL,
    channel_name    TEXT    DEFAULT '',
    title           TEXT    NOT NULL,
    content_summary TEXT    DEFAULT '',
    success         INTEGER DEFAULT 0,
    sent_at         TEXT    DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (monitor_run_id) REFERENCES monitor_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS monitor_annotations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_run_id INTEGER NOT NULL,
    code           TEXT    NOT NULL,
    is_successful  INTEGER DEFAULT 0,
    tags           TEXT    DEFAULT '',
    notes          TEXT    DEFAULT '',
    actual_return  REAL    DEFAULT NULL,
    annotated_at   TEXT    DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (monitor_run_id) REFERENCES monitor_runs(id) ON DELETE CASCADE,
    UNIQUE(monitor_run_id, code)
);

CREATE TABLE IF NOT EXISTS monitor_kline_data (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_run_id INTEGER NOT NULL,
    code           TEXT    NOT NULL,
    trade_date     TEXT    NOT NULL,
    open           REAL    NOT NULL,
    close          REAL    NOT NULL,
    high           REAL    NOT NULL,
    low            REAL    NOT NULL,
    volume         REAL    NOT NULL,
    FOREIGN KEY (monitor_run_id) REFERENCES monitor_runs(id) ON DELETE CASCADE,
    UNIQUE(monitor_run_id, code, trade_date)
);
"""

# ── 增量迁移：补齐旧库缺失的列 ──
_MIGRATIONS = [
    "ALTER TABLE monitor_results ADD COLUMN score_weekly INTEGER DEFAULT 50",
    "ALTER TABLE monitor_results ADD COLUMN name TEXT DEFAULT ''",
    "UPDATE monitor_results SET name = ("
    "  SELECT p.name FROM pool_stocks p"
    "  WHERE p.code = monitor_results.code"
    ") WHERE name = ''",
    "ALTER TABLE monitor_results ADD COLUMN stop_tight REAL DEFAULT 0.0",
    "ALTER TABLE monitor_annotations ADD COLUMN return_3d REAL DEFAULT NULL",
    "ALTER TABLE monitor_annotations ADD COLUMN return_7d REAL DEFAULT NULL",
]

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_pool_code ON pool_stocks(code);
CREATE INDEX IF NOT EXISTS idx_pool_active ON pool_stocks(is_active);
CREATE INDEX IF NOT EXISTS idx_monitor_runs_date ON monitor_runs(run_date);
CREATE INDEX IF NOT EXISTS idx_monitor_results_run ON monitor_results(monitor_run_id);
CREATE INDEX IF NOT EXISTS idx_monitor_results_code ON monitor_results(code);
CREATE INDEX IF NOT EXISTS idx_monitor_results_triggered ON monitor_results(is_triggered);
CREATE INDEX IF NOT EXISTS idx_monitor_results_signal ON monitor_results(signal_type);
CREATE INDEX IF NOT EXISTS idx_notify_log_run ON notify_log(monitor_run_id);
CREATE INDEX IF NOT EXISTS idx_monitor_annotations_run_code ON monitor_annotations(monitor_run_id, code);
CREATE INDEX IF NOT EXISTS idx_monitor_annotations_successful ON monitor_annotations(is_successful);
CREATE INDEX IF NOT EXISTS idx_monitor_kline_run_code_date ON monitor_kline_data(monitor_run_id, code, trade_date);
CREATE INDEX IF NOT EXISTS idx_monitor_kline_code_date ON monitor_kline_data(code, trade_date);
"""


class MonitorDB:
    """SQLite database manager for stock pool monitoring."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> MonitorDB:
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
                pass  # 列已存在，跳过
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
        """添加股票到池，返回 id。如已存在则更新 name/tags/notes 并激活。"""
        cur = self.conn.execute(
            "INSERT INTO pool_stocks (code, name, tags, notes) "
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
                    "INSERT INTO pool_stocks (code, name) VALUES (?, ?) "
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
            "UPDATE pool_stocks SET is_active = 0 WHERE code = ?", (code,)
        )
        return cur.rowcount > 0

    def list_pool_stocks(self, tag: str | None = None) -> list[dict]:
        """列出活跃的池中股票。"""
        if tag:
            rows = self.conn.execute(
                "SELECT * FROM pool_stocks WHERE is_active = 1 AND tags LIKE ? "
                "ORDER BY id",
                (f"%{tag}%",),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM pool_stocks WHERE is_active = 1 ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_active_pool_codes(self) -> list[str]:
        """获取所有活跃股票代码。"""
        rows = self.conn.execute(
            "SELECT code FROM pool_stocks WHERE is_active = 1 ORDER BY id"
        ).fetchall()
        return [r["code"] for r in rows]

    # ── 监控运行 ──────────────────────────────────────────

    def create_monitor_run(self, pool_size: int,
                           config: dict, summary: dict,
                           status: str = "success",
                           error_msg: str = "") -> int:
        """创建监控运行记录，返回 run_id。"""
        now = datetime.now()
        cur = self.conn.execute(
            "INSERT INTO monitor_runs "
            "(run_date, run_time, pool_size, scored_count, triggered_count, "
            "config_json, summary_json, status, error_msg) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (now.strftime("%Y-%m-%d"), now.strftime("%H:%M"),
             pool_size, summary.get("scored_count", 0),
             summary.get("triggered_count", 0),
             json.dumps(config, ensure_ascii=False),
             json.dumps(summary, ensure_ascii=False),
             status, error_msg),
        )
        return cur.lastrowid

    def update_monitor_run(self, run_id: int, **kwargs) -> None:
        """更新运行记录字段。"""
        sets = []
        params: list[Any] = []
        for key in ("scored_count", "triggered_count", "status", "error_msg",
                     "summary_json"):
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
            f"UPDATE monitor_runs SET {', '.join(sets)} WHERE id = ?", params
        )

    def list_monitor_runs(self, limit: int = 30) -> list[dict]:
        """列出最近的监控运行。"""
        rows = self.conn.execute(
            "SELECT * FROM monitor_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["config_json"] = json.loads(d.get("config_json", "{}"))
            d["summary_json"] = json.loads(d.get("summary_json", "{}"))
            result.append(d)
        return result

    def get_monitor_run(self, run_id: int) -> dict | None:
        """获取单次运行详情。"""
        row = self.conn.execute(
            "SELECT * FROM monitor_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["config_json"] = json.loads(d.get("config_json", "{}"))
        d["summary_json"] = json.loads(d.get("summary_json", "{}"))
        return d

    # ── 监控结果 ──────────────────────────────────────────

    def save_monitor_results(self, run_id: int, results: list[dict]) -> None:
        """批量保存监控评分结果。"""
        self.conn.executemany(
            "INSERT OR REPLACE INTO monitor_results "
            "(monitor_run_id, code, name, close_price, change_pct, vol_ratio, "
            "position_pct, score_trend, score_weekly, score_position, score_volume, "
            "score_abnormal, score_rr, bonus, total, grade, verdict, "
            "signal_type, signal_name, trend_class, stop_price, stop_tight, target_price, "
            "rr_ratio, comment) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?, ?, ?, ?, ?, ?, ?)",
            [(
                run_id, r["code"], r.get("name", ""), r["close"], r["change_pct"],
                r["vol_ratio"], r["position_pct"],
                r["trend"], r["weekly_trend"], r["position"], r["volume"],
                r["abnormal"], r["rr_score"], r["bonus"],
                r["total"], r["grade"], r["verdict"], r["signal_type"],
                r["signal_name"], r["trend_class"], r["stop"], r.get("stop_tight", 0),
                r["target"], r["rr_ratio"], r["comment"],
            ) for r in results],
        )

    def get_monitor_results(self, run_id: int) -> list[dict]:
        """获取某次运行的全部结果。"""
        rows = self.conn.execute(
            "SELECT * FROM monitor_results WHERE monitor_run_id = ? "
            "ORDER BY total DESC",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def query_monitor_results(self, run_id: int,
                              verdict: str | None = None,
                              signal_type: str | None = None,
                              min_total: float | None = None) -> list[dict]:
        """带筛选条件的监控结果查询。"""
        clauses = ["monitor_run_id = ?"]
        params: list[Any] = [run_id]
        if verdict is not None:
            clauses.append("verdict = ?")
            params.append(verdict)
        if signal_type is not None:
            clauses.append("signal_type = ?")
            params.append(signal_type)
        if min_total is not None:
            clauses.append("total >= ?")
            params.append(min_total)

        where = " AND ".join(clauses)
        rows = self.conn.execute(
            f"SELECT * FROM monitor_results WHERE {where} "
            "ORDER BY total DESC",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def query_monitor_results_multi(
        self,
        run_id: int,
        verdicts: list[str] | None = None,
        signal_types: list[str] | None = None,
        min_total: float | None = None,
    ) -> list[dict]:
        """带筛选条件的监控结果查询（支持列表参数）。"""
        clauses = ["monitor_run_id = ?"]
        params: list[Any] = [run_id]
        if verdicts:
            placeholders = ",".join("?" * len(verdicts))
            clauses.append(f"verdict IN ({placeholders})")
            params.extend(verdicts)
        if signal_types:
            placeholders = ",".join("?" * len(signal_types))
            clauses.append(f"signal_type IN ({placeholders})")
            params.extend(signal_types)
        if min_total is not None:
            clauses.append("total >= ?")
            params.append(min_total)

        where = " AND ".join(clauses)
        rows = self.conn.execute(
            f"SELECT * FROM monitor_results WHERE {where} "
            "ORDER BY total DESC",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_triggered(self, run_id: int, codes: list[str]) -> None:
        """标记触发通知的股票。"""
        if not codes:
            return
        placeholders = ",".join("?" * len(codes))
        self.conn.execute(
            f"UPDATE monitor_results SET is_triggered = 1 "
            f"WHERE monitor_run_id = ? AND code IN ({placeholders})",
            [run_id] + codes,
        )

    def delete_monitor_run(self, run_id: int) -> bool:
        """删除一次监控运行及其关联数据（级联删除）。"""
        cur = self.conn.execute("DELETE FROM monitor_runs WHERE id = ?", (run_id,))
        return cur.rowcount > 0

    def get_stock_history(self, code: str, days: int = 30) -> list[dict]:
        """获取某股票的历史监控结果。"""
        rows = self.conn.execute(
            "SELECT mr.*, mrun.run_date, mrun.run_time "
            "FROM monitor_results mr "
            "JOIN monitor_runs mrun ON mr.monitor_run_id = mrun.id "
            "WHERE mr.code = ? "
            "ORDER BY mrun.run_date DESC LIMIT ?",
            (code, days),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── 监控标注 ──────────────────────────────────────────

    def annotate_stock(self, run_id: int, code: str,
                       is_successful: bool | None = None,
                       tags: str | None = None,
                       notes: str | None = None,
                       actual_return: float | None = None) -> bool:
        """新增或更新监控股票标注。"""
        existing = self.conn.execute(
            "SELECT * FROM monitor_annotations "
            "WHERE monitor_run_id = ? AND code = ?",
            (run_id, code),
        ).fetchone()

        if existing is None:
            self.conn.execute(
                "INSERT INTO monitor_annotations "
                "(monitor_run_id, code, is_successful, tags, notes, actual_return) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, code,
                 1 if is_successful is True else (0 if is_successful is False else None),
                 tags or "", notes or "", actual_return),
            )
            return True

        sets: list[str] = []
        params: list[Any] = []
        if is_successful is not None:
            sets.append("is_successful = ?")
            params.append(1 if is_successful else 0)
        if tags is not None:
            sets.append("tags = ?")
            params.append(tags)
        if notes is not None:
            sets.append("notes = ?")
            params.append(notes)
        if actual_return is not None:
            sets.append("actual_return = ?")
            params.append(actual_return)

        if not sets:
            return False

        params.extend([run_id, code])
        self.conn.execute(
            f"UPDATE monitor_annotations SET {', '.join(sets)} "
            "WHERE monitor_run_id = ? AND code = ?",
            params,
        )
        return True

    def get_annotations(self, run_id: int) -> list[dict]:
        """获取某次监控运行的全部标注。"""
        rows = self.conn.execute(
            "SELECT * FROM monitor_annotations WHERE monitor_run_id = ?",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def query_results_with_annotations(self, run_id: int, **filters) -> list[dict]:
        """带标注状态的监控结果查询（LEFT JOIN monitor_annotations）。"""
        clauses = ["r.monitor_run_id = ?"]
        params: list[Any] = [run_id]

        verdict = filters.get("verdict")
        if verdict is not None:
            clauses.append("r.verdict = ?")
            params.append(verdict)
        signal_type = filters.get("signal_type")
        if signal_type is not None:
            clauses.append("r.signal_type = ?")
            params.append(signal_type)
        min_total = filters.get("min_total")
        if min_total is not None:
            clauses.append("r.total >= ?")
            params.append(min_total)

        annotation_status = filters.get("annotation_status")
        if annotation_status == "success":
            clauses.append("a.is_successful = 1")
        elif annotation_status == "fail":
            clauses.append("a.is_successful = 0")
        elif annotation_status == "unmarked":
            clauses.append("a.is_successful IS NULL")

        where = " AND ".join(clauses)
        sql = (
            "SELECT r.*, "
            "  a.is_successful, a.tags AS ann_tags, a.notes AS ann_notes, "
            "  a.actual_return, a.return_3d, a.return_7d "
            "FROM monitor_results r "
            "LEFT JOIN monitor_annotations a "
            "  ON r.monitor_run_id = a.monitor_run_id AND r.code = a.code "
            f"WHERE {where} ORDER BY r.total DESC"
        )
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_annotation_stats(self, run_id: int) -> dict:
        """返回监控标注统计。"""
        total = self.conn.execute(
            "SELECT COUNT(*) FROM monitor_results WHERE monitor_run_id = ?",
            (run_id,),
        ).fetchone()[0]
        success = self.conn.execute(
            "SELECT COUNT(*) FROM monitor_annotations "
            "WHERE monitor_run_id = ? AND is_successful = 1", (run_id,)
        ).fetchone()[0]
        fail = self.conn.execute(
            "SELECT COUNT(*) FROM monitor_annotations "
            "WHERE monitor_run_id = ? AND is_successful = 0", (run_id,)
        ).fetchone()[0]
        return {"success": success, "fail": fail, "unmarked": total - success - fail}

    def batch_update_review(self, run_id: int,
                            review_data: list[dict]) -> int:
        """批量更新监控复盘结果。逻辑同 StockRaterDB.batch_update_review。"""
        count = 0
        for item in review_data:
            code = item["code"]
            existing = self.conn.execute(
                "SELECT notes, tags FROM monitor_annotations "
                "WHERE monitor_run_id = ? AND code = ?",
                (run_id, code),
            ).fetchone()

            has_manual = (existing is not None
                          and (existing["notes"] or existing["tags"]))

            if has_manual:
                sets, params = [], []
                if item.get("return_3d") is not None:
                    sets.append("return_3d = ?")
                    params.append(item["return_3d"])
                if item.get("return_7d") is not None:
                    sets.append("return_7d = ?")
                    params.append(item["return_7d"])
                if sets:
                    params.extend([run_id, code])
                    self.conn.execute(
                        f"UPDATE monitor_annotations SET {', '.join(sets)} "
                        "WHERE monitor_run_id = ? AND code = ?", params,
                    )
            else:
                is_ok = 1 if item.get("is_successful") else 0
                self.conn.execute(
                    "INSERT INTO monitor_annotations "
                    "(monitor_run_id, code, is_successful, return_3d, return_7d, notes, tags) "
                    "VALUES (?, ?, ?, ?, ?, '', '') "
                    "ON CONFLICT(monitor_run_id, code) DO UPDATE SET "
                    "is_successful = excluded.is_successful, "
                    "return_3d = COALESCE(excluded.return_3d, monitor_annotations.return_3d), "
                    "return_7d = COALESCE(excluded.return_7d, monitor_annotations.return_7d)",
                    (run_id, code, is_ok,
                     item.get("return_3d"), item.get("return_7d")),
                )
            count += 1
        return count

    def clear_annotation(self, run_id: int, code: str) -> bool:
        """删除监控标注记录。"""
        cur = self.conn.execute(
            "DELETE FROM monitor_annotations "
            "WHERE monitor_run_id = ? AND code = ?",
            (run_id, code),
        )
        return cur.rowcount > 0

    # ── 监控K线数据 ──────────────────────────────────────

    def save_kline_batch(self, run_id: int, data_dir: Path) -> int:
        """批量读取 data_dir 下所有 CSV 保存到 monitor_kline_data。"""
        import csv as _csv
        total = 0
        for csv_file in sorted(data_dir.glob("*.csv")):
            if csv_file.name.startswith("rating_report"):
                continue
            code = csv_file.stem
            rows = []
            with open(csv_file, "r", encoding="utf-8") as f:
                reader = _csv.DictReader(f)
                for row in reader:
                    rows.append((
                        run_id, code, row["date"],
                        float(row["open"]), float(row["close"]),
                        float(row["high"]), float(row["low"]),
                        float(row["volume"]),
                    ))
            if rows:
                self.conn.executemany(
                    "INSERT OR REPLACE INTO monitor_kline_data "
                    "(monitor_run_id, code, trade_date, open, close, high, low, volume) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
                total += len(rows)
        return total

    def save_kline_data(self, run_id: int, code: str,
                        rows: list[dict]) -> None:
        """从字典列表保存单只股票的K线数据。"""
        if not rows:
            return
        self.conn.executemany(
            "INSERT OR REPLACE INTO monitor_kline_data "
            "(monitor_run_id, code, trade_date, open, close, high, low, volume) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(run_id, code, row["date"],
              float(row["open"]), float(row["close"]),
              float(row["high"]), float(row["low"]),
              float(row["volume"])) for row in rows],
        )

    def get_kline_by_annotation_status(self, run_id: int,
                                       is_successful: bool) -> list[dict]:
        """获取标记为成功/失败的个股K线数据。"""
        rows = self.conn.execute(
            "SELECT k.code, k.trade_date AS date, "
            "  k.open, k.close, k.high, k.low, k.volume "
            "FROM monitor_kline_data k "
            "INNER JOIN monitor_annotations a "
            "  ON k.monitor_run_id = a.monitor_run_id AND k.code = a.code "
            "WHERE k.monitor_run_id = ? AND a.is_successful = ? "
            "ORDER BY k.code, k.trade_date",
            (run_id, 1 if is_successful else 0),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── 通知日志 ──────────────────────────────────────────

    def save_notify_log(self, run_id: int, channel: str,
                        channel_name: str, title: str,
                        content_summary: str, success: bool) -> None:
        """记录通知发送日志。"""
        self.conn.execute(
            "INSERT INTO notify_log "
            "(monitor_run_id, channel, channel_name, title, content_summary, success) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, channel, channel_name, title,
             content_summary[:200] if content_summary else "",
             1 if success else 0),
        )

    # ── 清理 ──────────────────────────────────────────────

    def cleanup_dir(self, data_dir: Path) -> int:
        """删除目录中所有 .csv 文件，返回删除数量。"""
        deleted = 0
        for f in data_dir.iterdir():
            if f.name.startswith('.'):
                continue
            if f.is_file() and f.suffix == '.csv':
                f.unlink()
                deleted += 1
        return deleted
