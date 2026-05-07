# -*- coding: utf-8 -*-
"""
Stock_rater 数据库模块

SQLite 持久化存储评分运行结果，支持：
  - 运行记录管理（CRUD）
  - K线数据批量入库
  - 评分结果保存与查询
  - 用户标注（标记成功选股、添加备注）

用法：
  with StockRaterDB() as db:
      run_id = db.create_run("早盘扫描", 43, config, summary)
      db.save_imported_stocks(run_id, stocks)
      db.save_kline_batch(run_id, data_dir)
      db.save_rating_results(run_id, results)
      db.cleanup_data_raw(data_dir)
"""
from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "stock_rater.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    DEFAULT '',
    run_date     TEXT    NOT NULL,
    run_time     TEXT    NOT NULL,
    stock_count  INTEGER NOT NULL DEFAULT 0,
    config_json  TEXT    DEFAULT '{}',
    summary_json TEXT    DEFAULT '{}',
    created_at   TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS imported_stocks (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  INTEGER NOT NULL,
    code    TEXT    NOT NULL,
    name    TEXT    DEFAULT '',
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code)
);

CREATE TABLE IF NOT EXISTS kline_data (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     INTEGER NOT NULL,
    code       TEXT    NOT NULL,
    trade_date TEXT    NOT NULL,
    open       REAL    NOT NULL,
    close      REAL    NOT NULL,
    high       REAL    NOT NULL,
    low        REAL    NOT NULL,
    volume     REAL    NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code, trade_date)
);

CREATE TABLE IF NOT EXISTS rating_results (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id         INTEGER NOT NULL,
    code           TEXT    NOT NULL,
    name           TEXT    DEFAULT '',
    industry       TEXT    DEFAULT '',
    sub_industry   TEXT    DEFAULT '',
    rank           INTEGER DEFAULT 0,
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
    stop_tight     REAL    DEFAULT 0.0,
    target_price   REAL    DEFAULT 0.0,
    rr_ratio       REAL    DEFAULT 1.0,
    comment        TEXT    DEFAULT '',
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code)
);

CREATE TABLE IF NOT EXISTS stock_annotations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER NOT NULL,
    code          TEXT    NOT NULL,
    is_successful INTEGER DEFAULT 0,
    tags          TEXT    DEFAULT '',
    notes         TEXT    DEFAULT '',
    actual_return REAL    DEFAULT NULL,
    annotated_at  TEXT    DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code)
);
"""

# ── 增量迁移：补齐旧库缺失的列 ──
_MIGRATIONS = [
    "ALTER TABLE rating_results ADD COLUMN score_weekly INTEGER DEFAULT 50",
    "ALTER TABLE rating_results ADD COLUMN name TEXT DEFAULT ''",
    "UPDATE rating_results SET name = ("
    "  SELECT s.name FROM imported_stocks s"
    "  WHERE s.run_id = rating_results.run_id AND s.code = rating_results.code"
    ") WHERE name = ''",
    "ALTER TABLE rating_results ADD COLUMN stop_tight REAL DEFAULT 0.0",
    "ALTER TABLE stock_annotations ADD COLUMN return_3d REAL DEFAULT NULL",
    "ALTER TABLE stock_annotations ADD COLUMN return_7d REAL DEFAULT NULL",
    "ALTER TABLE rating_results ADD COLUMN industry TEXT DEFAULT ''",
    "ALTER TABLE rating_results ADD COLUMN sub_industry TEXT DEFAULT ''",
]

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_runs_date ON runs(run_date);
CREATE INDEX IF NOT EXISTS idx_imported_stocks_run_code ON imported_stocks(run_id, code);
CREATE INDEX IF NOT EXISTS idx_imported_stocks_code ON imported_stocks(code);
CREATE INDEX IF NOT EXISTS idx_kline_run_code_date ON kline_data(run_id, code, trade_date);
CREATE INDEX IF NOT EXISTS idx_kline_code_date ON kline_data(code, trade_date);
CREATE INDEX IF NOT EXISTS idx_rating_run_code ON rating_results(run_id, code);
CREATE INDEX IF NOT EXISTS idx_rating_run_id ON rating_results(run_id);
CREATE INDEX IF NOT EXISTS idx_rating_verdict ON rating_results(verdict);
CREATE INDEX IF NOT EXISTS idx_rating_signal ON rating_results(signal_type);
CREATE INDEX IF NOT EXISTS idx_annotations_run_code ON stock_annotations(run_id, code);
CREATE INDEX IF NOT EXISTS idx_annotations_successful ON stock_annotations(is_successful);
"""


class StockRaterDB:
    """SQLite database manager for Stock_rater."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> StockRaterDB:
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

    # ── Run 管理 ──────────────────────────────────────────

    def create_run(self, name: str, stock_count: int,
                   config: dict, summary: dict) -> int:
        """创建运行记录，返回 run_id。"""
        from datetime import datetime
        now = datetime.now()
        cur = self.conn.execute(
            "INSERT INTO runs (name, run_date, run_time, stock_count, config_json, summary_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, now.strftime("%Y-%m-%d"), now.strftime("%H:%M"),
             stock_count, json.dumps(config, ensure_ascii=False),
             json.dumps(summary, ensure_ascii=False)),
        )
        return cur.lastrowid

    def get_run(self, run_id: int) -> dict | None:
        """获取单次运行详情。"""
        row = self.conn.execute(
            "SELECT * FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["config_json"] = json.loads(d.get("config_json", "{}"))
        d["summary_json"] = json.loads(d.get("summary_json", "{}"))
        return d

    def list_runs(self, limit: int = 50) -> list[dict]:
        """列出最近的运行记录，按时间倒序。"""
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_run(self, run_id: int) -> bool:
        """删除一次运行及其所有关联数据（级联删除）。"""
        cur = self.conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        return cur.rowcount > 0

    def update_run_name(self, run_id: int, name: str) -> bool:
        """修改运行记录的名称。"""
        cur = self.conn.execute(
            "UPDATE runs SET name = ? WHERE id = ?", (name, run_id)
        )
        return cur.rowcount > 0

    # ── 导入列表 ──────────────────────────────────────────

    def save_imported_stocks(self, run_id: int,
                             stocks: list[tuple[str, str]]) -> None:
        """批量保存导入的股票列表。stocks: [(code, name), ...]"""
        self.conn.executemany(
            "INSERT OR REPLACE INTO imported_stocks (run_id, code, name) "
            "VALUES (?, ?, ?)",
            [(run_id, code, name) for code, name in stocks],
        )

    # ── K线数据 ──────────────────────────────────────────

    def save_kline_batch(self, run_id: int, data_dir: Path) -> int:
        """批量读取 data_dir 下所有 CSV 文件保存到 kline_data，返回总行数。"""
        total = 0
        for csv_file in sorted(data_dir.glob("*.csv")):
            if csv_file.name.startswith("rating_report"):
                continue
            code = csv_file.stem
            rows = []
            with open(csv_file, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    rows.append((
                        run_id, code, row["date"],
                        float(row["open"]), float(row["close"]),
                        float(row["high"]), float(row["low"]),
                        float(row["volume"]),
                    ))
            if rows:
                self.conn.executemany(
                    "INSERT OR REPLACE INTO kline_data "
                    "(run_id, code, trade_date, open, close, high, low, volume) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
                total += len(rows)
        return total

    # ── 评分结果 ──────────────────────────────────────────

    def save_rating_results(self, run_id: int, results: list[dict]) -> None:
        """批量保存评分结果。results: list of dicts with RatingResult fields。"""
        self.conn.executemany(
            "INSERT OR REPLACE INTO rating_results "
            "(run_id, code, name, industry, sub_industry, rank, close_price, change_pct, vol_ratio, position_pct, "
            "score_trend, score_weekly, score_position, score_volume, score_abnormal, score_rr, bonus, "
            "total, grade, verdict, signal_type, signal_name, trend_class, "
            "stop_price, stop_tight, target_price, rr_ratio, comment) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(
                run_id, r["code"], r.get("name", ""),
                r.get("industry", ""), r.get("sub_industry", ""),
                r["rank"], r["close"], r["change_pct"],
                r["vol_ratio"], r["position_pct"], r["trend"], r["weekly_trend"],
                r["position"],
                r["volume"], r["abnormal"], r["rr_score"], r["bonus"],
                r["total"], r["grade"], r["verdict"], r["signal_type"],
                r["signal_name"], r["trend_class"], r["stop"], r.get("stop_tight", 0),
                r["target"], r["rr_ratio"], r["comment"],
            ) for r in results],
        )

    def get_rating_results(self, run_id: int) -> list[dict]:
        """获取某次运行的全部评分结果。"""
        rows = self.conn.execute(
            "SELECT * FROM rating_results WHERE run_id = ? ORDER BY rank",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def query_results(self, run_id: int, verdict: str | None = None,
                      signal_type: str | None = None,
                      min_total: float | None = None) -> list[dict]:
        """带筛选条件的评分结果查询。"""
        clauses = ["run_id = ?"]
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
            f"SELECT * FROM rating_results WHERE {where} ORDER BY rank",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    # ── 用户标注 ──────────────────────────────────────────

    def annotate_stock(self, run_id: int, code: str,
                       is_successful: bool | None = None,
                       tags: str | None = None,
                       notes: str | None = None,
                       actual_return: float | None = None) -> bool:
        """新增或更新股票标注，仅更新非 None 的字段。"""
        # 检查是否已存在
        existing = self.conn.execute(
            "SELECT * FROM stock_annotations WHERE run_id = ? AND code = ?",
            (run_id, code),
        ).fetchone()

        if existing is None:
            # 新增
            self.conn.execute(
                "INSERT INTO stock_annotations "
                "(run_id, code, is_successful, tags, notes, actual_return) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, code,
                 1 if is_successful is True else (0 if is_successful is False else None),
                 tags or "", notes or "", actual_return),
            )
            return True

        # 部分更新：只更新非 None 的字段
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
            f"UPDATE stock_annotations SET {', '.join(sets)} "
            "WHERE run_id = ? AND code = ?",
            params,
        )
        return True

    def get_annotations(self, run_id: int) -> list[dict]:
        """获取某次运行的全部标注。"""
        rows = self.conn.execute(
            "SELECT * FROM stock_annotations WHERE run_id = ?", (run_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_successful_picks(self, limit: int = 100) -> list[dict]:
        """查询所有被标记为成功的选股（跨所有运行）。"""
        rows = self.conn.execute(
            "SELECT a.*, r.total, r.grade, r.verdict, r.signal_type, r.signal_name, "
            "       r.close_price, r.comment, "
            "       run.run_date, run.run_time, run.name as run_name "
            "FROM stock_annotations a "
            "JOIN rating_results r ON a.run_id = r.run_id AND a.code = r.code "
            "JOIN runs run ON a.run_id = run.id "
            "WHERE a.is_successful = 1 "
            "ORDER BY a.annotated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def query_results_with_annotations(self, run_id: int, **filters) -> list[dict]:
        """带标注状态的评分结果查询（LEFT JOIN stock_annotations）。"""
        clauses = ["r.run_id = ?"]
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
            "FROM rating_results r "
            "LEFT JOIN stock_annotations a "
            "  ON r.run_id = a.run_id AND r.code = a.code "
            f"WHERE {where} ORDER BY r.rank"
        )
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_annotation_stats(self, run_id: int) -> dict:
        """返回标注统计：success/fail/unmarked 数量。"""
        total = self.conn.execute(
            "SELECT COUNT(*) FROM rating_results WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        success = self.conn.execute(
            "SELECT COUNT(*) FROM stock_annotations "
            "WHERE run_id = ? AND is_successful = 1", (run_id,)
        ).fetchone()[0]
        fail = self.conn.execute(
            "SELECT COUNT(*) FROM stock_annotations "
            "WHERE run_id = ? AND is_successful = 0", (run_id,)
        ).fetchone()[0]
        return {"success": success, "fail": fail, "unmarked": total - success - fail}

    def get_kline_by_annotation_status(self, run_id: int,
                                       is_successful: bool) -> list[dict]:
        """获取标记为成功/失败的个股K线数据。"""
        rows = self.conn.execute(
            "SELECT k.code, k.trade_date AS date, "
            "  k.open, k.close, k.high, k.low, k.volume "
            "FROM kline_data k "
            "INNER JOIN stock_annotations a "
            "  ON k.run_id = a.run_id AND k.code = a.code "
            "WHERE k.run_id = ? AND a.is_successful = ? "
            "ORDER BY k.code, k.trade_date",
            (run_id, 1 if is_successful else 0),
        ).fetchall()
        return [dict(r) for r in rows]

    def batch_update_review(self, run_id: int,
                            review_data: list[dict]) -> int:
        """批量更新复盘结果。

        review_data: [{'code': str, 'return_3d': float|None,
                       'return_7d': float|None, 'is_successful': bool}, ...]
        对已有手动标注（notes 或 tags 非空）的股票仅更新 return 字段，
        不覆盖 is_successful。
        返回更新数量。
        """
        count = 0
        for item in review_data:
            code = item["code"]
            existing = self.conn.execute(
                "SELECT notes, tags FROM stock_annotations "
                "WHERE run_id = ? AND code = ?",
                (run_id, code),
            ).fetchone()

            has_manual = (existing is not None
                          and (existing["notes"] or existing["tags"]))

            if has_manual:
                # 仅更新 return 字段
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
                        f"UPDATE stock_annotations SET {', '.join(sets)} "
                        "WHERE run_id = ? AND code = ?", params,
                    )
            else:
                # 完整写入
                is_ok = 1 if item.get("is_successful") else 0
                self.conn.execute(
                    "INSERT INTO stock_annotations "
                    "(run_id, code, is_successful, return_3d, return_7d, notes, tags) "
                    "VALUES (?, ?, ?, ?, ?, '', '') "
                    "ON CONFLICT(run_id, code) DO UPDATE SET "
                    "is_successful = excluded.is_successful, "
                    "return_3d = COALESCE(excluded.return_3d, stock_annotations.return_3d), "
                    "return_7d = COALESCE(excluded.return_7d, stock_annotations.return_7d)",
                    (run_id, code, is_ok,
                     item.get("return_3d"), item.get("return_7d")),
                )
            count += 1
        return count

    def clear_annotation(self, run_id: int, code: str) -> bool:
        """删除标注记录（恢复为未标记）。"""
        cur = self.conn.execute(
            "DELETE FROM stock_annotations WHERE run_id = ? AND code = ?",
            (run_id, code),
        )
        return cur.rowcount > 0

    def save_kline_data(self, run_id: int, code: str,
                        rows: list[dict]) -> None:
        """从字典列表保存单只股票的K线数据。"""
        if not rows:
            return
        self.conn.executemany(
            "INSERT OR REPLACE INTO kline_data "
            "(run_id, code, trade_date, open, close, high, low, volume) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(run_id, code, row["date"],
              float(row["open"]), float(row["close"]),
              float(row["high"]), float(row["low"]),
              float(row["volume"])) for row in rows],
        )

    # ── 清理 ──────────────────────────────────────────────

    def cleanup_data_raw(self, data_dir: Path) -> int:
        """删除 data_dir 中所有 .csv 和 .json 文件，返回删除数量。"""
        deleted = 0
        for f in data_dir.iterdir():
            if f.name.startswith('.'):
                continue
            if f.is_file() and f.suffix in ('.csv', '.json'):
                f.unlink()
                deleted += 1
        return deleted
