"""
brick_rater_db.py — 砖型图评分数据库模块

SQLite 持久化存储砖型图评分运行结果，与 StockRaterDB 接口一致。
"""
from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "brick_rater.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS brick_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    DEFAULT '',
    run_date     TEXT    NOT NULL,
    run_time     TEXT    NOT NULL,
    stock_count  INTEGER NOT NULL DEFAULT 0,
    mode         TEXT    DEFAULT 'aggressive',
    config_json  TEXT    DEFAULT '{}',
    summary_json TEXT    DEFAULT '{}',
    created_at   TEXT    DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS brick_imported_stocks (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  INTEGER NOT NULL,
    code    TEXT    NOT NULL,
    name    TEXT    DEFAULT '',
    FOREIGN KEY (run_id) REFERENCES brick_runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code)
);

CREATE TABLE IF NOT EXISTS brick_kline_data (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     INTEGER NOT NULL,
    code       TEXT    NOT NULL,
    trade_date TEXT    NOT NULL,
    open       REAL    NOT NULL,
    close      REAL    NOT NULL,
    high       REAL    NOT NULL,
    low        REAL    NOT NULL,
    volume     REAL    NOT NULL,
    FOREIGN KEY (run_id) REFERENCES brick_runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code, trade_date)
);

CREATE TABLE IF NOT EXISTS brick_rating_results (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id             INTEGER NOT NULL,
    code               TEXT    NOT NULL,
    name               TEXT    DEFAULT '',
    industry           TEXT    DEFAULT '',
    sub_industry       TEXT    DEFAULT '',
    rank               INTEGER DEFAULT 0,
    close_price        REAL    DEFAULT 0.0,
    change_pct         REAL    DEFAULT 0.0,
    brick_latest       REAL    DEFAULT 0.0,
    brick_prev         REAL    DEFAULT 0.0,
    brick_growth       REAL    DEFAULT 0.0,
    green_run          INTEGER DEFAULT 0,
    checks_passed      INTEGER DEFAULT 0,
    checks_total       INTEGER DEFAULT 0,
    score_brick_growth INTEGER DEFAULT 0,
    score_brick_height INTEGER DEFAULT 0,
    score_green_run    INTEGER DEFAULT 0,
    score_zxdq         INTEGER DEFAULT 50,
    score_weekly       INTEGER DEFAULT 50,
    score_kline        INTEGER DEFAULT 0,
    upper_shadow_ratio REAL    DEFAULT 0.0,
    first_red_brick_idx INTEGER DEFAULT -1,
    bonus              INTEGER DEFAULT 0,
    total              REAL    DEFAULT 0.0,
    grade              TEXT    DEFAULT 'C',
    verdict            TEXT    DEFAULT 'FAIL',
    comment            TEXT    DEFAULT '',
    FOREIGN KEY (run_id) REFERENCES brick_runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code)
);

CREATE TABLE IF NOT EXISTS brick_annotations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER NOT NULL,
    code          TEXT    NOT NULL,
    is_successful INTEGER DEFAULT 0,
    tags          TEXT    DEFAULT '',
    notes         TEXT    DEFAULT '',
    actual_return REAL    DEFAULT NULL,
    return_3d     REAL    DEFAULT NULL,
    return_7d     REAL    DEFAULT NULL,
    annotated_at  TEXT    DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (run_id) REFERENCES brick_runs(id) ON DELETE CASCADE,
    UNIQUE(run_id, code)
);
"""

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_brick_runs_date ON brick_runs(run_date);
CREATE INDEX IF NOT EXISTS idx_brick_imported_run_code ON brick_imported_stocks(run_id, code);
CREATE INDEX IF NOT EXISTS idx_brick_kline_run_code_date ON brick_kline_data(run_id, code, trade_date);
CREATE INDEX IF NOT EXISTS idx_brick_kline_code_date ON brick_kline_data(code, trade_date);
CREATE INDEX IF NOT EXISTS idx_brick_rating_run_code ON brick_rating_results(run_id, code);
CREATE INDEX IF NOT EXISTS idx_brick_rating_run_id ON brick_rating_results(run_id);
CREATE INDEX IF NOT EXISTS idx_brick_rating_verdict ON brick_rating_results(verdict);
CREATE INDEX IF NOT EXISTS idx_brick_annotations_run_code ON brick_annotations(run_id, code);
CREATE INDEX IF NOT EXISTS idx_brick_annotations_successful ON brick_annotations(is_successful);
"""

_MIGRATE_V1 = """
ALTER TABLE brick_rating_results ADD COLUMN score_kline INTEGER DEFAULT 0;
ALTER TABLE brick_rating_results ADD COLUMN upper_shadow_ratio REAL DEFAULT 0.0;
ALTER TABLE brick_rating_results ADD COLUMN first_red_brick_idx INTEGER DEFAULT -1;
"""

_MIGRATE_V2 = """
ALTER TABLE brick_rating_results ADD COLUMN industry TEXT DEFAULT '';
ALTER TABLE brick_rating_results ADD COLUMN sub_industry TEXT DEFAULT '';
"""


class BrickRaterDB:
    """砖型图评分数据库"""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self._conn: sqlite3.Connection | None = None

    def __enter__(self) -> "BrickRaterDB":
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(_CREATE_TABLES)
        self._conn.executescript(_CREATE_INDEXES)
        # 迁移已有数据库，新增 K 线形态相关列
        for stmt in _MIGRATE_V1.strip().split(";"):
            stmt = stmt.strip()
            if stmt:
                try:
                    self._conn.execute(stmt)
                except sqlite3.OperationalError:
                    pass  # 列已存在
        # V2: 行业信息
        for stmt in _MIGRATE_V2.strip().split(";"):
            stmt = stmt.strip()
            if stmt:
                try:
                    self._conn.execute(stmt)
                except sqlite3.OperationalError:
                    pass  # 列已存在
        self._conn.commit()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._conn:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
            self._conn.close()
            self._conn = None

    def _cursor(self):
        return self._conn.cursor()

    # ── 运行管理 ─────────────────────────────────────────

    def create_run(
        self, name: str, stock_count: int,
        mode: str = "aggressive",
        config: dict | None = None,
        summary: dict | None = None,
    ) -> int:
        from datetime import datetime
        now = datetime.now()
        cur = self._cursor()
        cur.execute(
            """INSERT INTO brick_runs (name, run_date, run_time, stock_count, mode, config_json, summary_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                name,
                now.strftime("%Y-%m-%d"),
                now.strftime("%H:%M"),
                stock_count,
                mode,
                json.dumps(config or {}, ensure_ascii=False),
                json.dumps(summary or {}, ensure_ascii=False),
            ),
        )
        return cur.lastrowid

    def get_run(self, run_id: int) -> dict | None:
        cur = self._cursor()
        cur.execute("SELECT * FROM brick_runs WHERE id = ?", (run_id,))
        row = cur.fetchone()
        if row is None:
            return None
        d = dict(row)
        d["config_json"] = json.loads(d.get("config_json", "{}"))
        d["summary_json"] = json.loads(d.get("summary_json", "{}"))
        return d

    def list_runs(self, limit: int = 50) -> list[dict]:
        cur = self._cursor()
        cur.execute(
            "SELECT id, name, run_date, run_time, stock_count, mode, summary_json, created_at "
            "FROM brick_runs ORDER BY id DESC LIMIT ?", (limit,)
        )
        rows = cur.fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["summary_json"] = json.loads(d.get("summary_json", "{}"))
            result.append(d)
        return result

    def delete_run(self, run_id: int) -> bool:
        cur = self._cursor()
        cur.execute("DELETE FROM brick_runs WHERE id = ?", (run_id,))
        return cur.rowcount > 0

    def update_run_name(self, run_id: int, name: str) -> bool:
        cur = self._cursor()
        cur.execute("UPDATE brick_runs SET name = ? WHERE id = ?", (name, run_id))
        return cur.rowcount > 0

    # ── 股票导入 ─────────────────────────────────────────

    def save_imported_stocks(self, run_id: int, stocks: list[tuple[str, str]]) -> None:
        cur = self._cursor()
        cur.executemany(
            "INSERT OR REPLACE INTO brick_imported_stocks (run_id, code, name) VALUES (?, ?, ?)",
            [(run_id, code, name) for code, name in stocks],
        )

    # ── K线数据 ──────────────────────────────────────────

    def save_kline_batch(self, run_id: int, data_dir: Path) -> int:
        total = 0
        cur = self._cursor()
        for fpath in sorted(data_dir.glob("*.csv")):
            if fpath.name.startswith("rating_report"):
                continue
            code = fpath.stem
            rows = []
            with open(fpath, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    rows.append((
                        run_id, code, row["date"],
                        float(row["open"]), float(row["close"]),
                        float(row["high"]), float(row["low"]), float(row["volume"]),
                    ))
            if rows:
                cur.executemany(
                    """INSERT OR REPLACE INTO brick_kline_data
                       (run_id, code, trade_date, open, close, high, low, volume)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    rows,
                )
                total += len(rows)
        return total

    def save_kline_data(self, run_id: int, code: str, rows: list[dict]) -> None:
        if not rows:
            return
        cur = self._cursor()
        cur.executemany(
            """INSERT OR REPLACE INTO brick_kline_data
               (run_id, code, trade_date, open, close, high, low, volume)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [(run_id, code, r["date"], r["open"], r["close"],
              r["high"], r["low"], r["volume"]) for r in rows],
        )

    # ── 评分结果 ─────────────────────────────────────────

    def save_rating_results(self, run_id: int, results: list[dict]) -> None:
        cur = self._cursor()
        rows = []
        for r in results:
            rows.append((
                run_id, r["code"], r.get("name", ""),
                r.get("industry", ""), r.get("sub_industry", ""),
                r.get("rank", 0),
                r.get("close_price", 0.0), r.get("change_pct", 0.0),
                r.get("brick_latest", 0.0), r.get("brick_prev", 0.0),
                r.get("brick_growth", 0.0), r.get("green_run", 0),
                r.get("checks_passed", 0), r.get("checks_total", 0),
                r.get("score_brick_growth", 0), r.get("score_brick_height", 0),
                r.get("score_green_run", 0), r.get("score_zxdq", 50),
                r.get("score_weekly", 50), r.get("score_kline", 0),
                r.get("upper_shadow_ratio", 0.0), r.get("first_red_brick_idx", -1),
                r.get("bonus", 0),
                r.get("total", 0.0), r.get("grade", "C"),
                r.get("verdict", "FAIL"), r.get("comment", ""),
            ))
        cur.executemany(
            """INSERT OR REPLACE INTO brick_rating_results
               (run_id, code, name, industry, sub_industry, rank, close_price, change_pct,
                brick_latest, brick_prev, brick_growth, green_run,
                checks_passed, checks_total,
                score_brick_growth, score_brick_height, score_green_run,
                score_zxdq, score_weekly, score_kline,
                upper_shadow_ratio, first_red_brick_idx, bonus,
                total, grade, verdict, comment)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )

    def get_rating_results(self, run_id: int) -> list[dict]:
        cur = self._cursor()
        cur.execute(
            "SELECT * FROM brick_rating_results WHERE run_id = ? ORDER BY rank",
            (run_id,),
        )
        return [dict(r) for r in cur.fetchall()]

    def query_results(
        self, run_id: int,
        verdict: str | None = None,
        min_total: float | None = None,
    ) -> list[dict]:
        sql = "SELECT * FROM brick_rating_results WHERE run_id = ?"
        params = [run_id]
        if verdict:
            sql += " AND verdict = ?"
            params.append(verdict)
        if min_total:
            sql += " AND total >= ?"
            params.append(min_total)
        sql += " ORDER BY rank"
        cur = self._cursor()
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def query_results_multi(
        self,
        run_id: int,
        verdicts: list[str] | None = None,
        min_total: float | None = None,
    ) -> list[dict]:
        """带筛选条件的评分结果查询（支持列表参数）。"""
        sql = "SELECT * FROM brick_rating_results WHERE run_id = ?"
        params = [run_id]
        if verdicts:
            placeholders = ",".join("?" * len(verdicts))
            sql += f" AND verdict IN ({placeholders})"
            params.extend(verdicts)
        if min_total:
            sql += " AND total >= ?"
            params.append(min_total)
        sql += " ORDER BY rank"
        cur = self._cursor()
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def query_results_with_annotations(
        self, run_id: int,
        verdict: str | None = None,
        min_total: float | None = None,
        annotation_status: str | None = None,
    ) -> list[dict]:
        sql = """SELECT r.*, a.is_successful, a.tags AS ann_tags, a.notes AS ann_notes,
                        a.actual_return, a.return_3d, a.return_7d
                 FROM brick_rating_results r
                 LEFT JOIN brick_annotations a ON r.run_id = a.run_id AND r.code = a.code
                 WHERE r.run_id = ?"""
        params = [run_id]
        if verdict:
            sql += " AND r.verdict = ?"
            params.append(verdict)
        if min_total:
            sql += " AND r.total >= ?"
            params.append(min_total)
        if annotation_status == "success":
            sql += " AND a.is_successful = 1"
        elif annotation_status == "fail":
            sql += " AND a.is_successful = 0"
        elif annotation_status == "unmarked":
            sql += " AND a.is_successful IS NULL"
        sql += " ORDER BY r.rank"
        cur = self._cursor()
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    # ── 标注 ─────────────────────────────────────────────

    def annotate_stock(
        self, run_id: int, code: str,
        is_successful: bool | None = None,
        tags: str | None = None,
        notes: str | None = None,
        actual_return: float | None = None,
    ) -> bool:
        cur = self._cursor()
        cur.execute(
            "SELECT id FROM brick_annotations WHERE run_id = ? AND code = ?",
            (run_id, code),
        )
        existing = cur.fetchone()
        if existing is None:
            cur.execute(
                """INSERT INTO brick_annotations (run_id, code, is_successful, tags, notes, actual_return)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, code,
                 1 if is_successful else (0 if is_successful is False else None),
                 tags or "", notes or "", actual_return),
            )
            return True
        # 部分更新
        updates = []
        params = []
        if is_successful is not None:
            updates.append("is_successful = ?")
            params.append(1 if is_successful else 0)
        if tags is not None:
            updates.append("tags = ?")
            params.append(tags)
        if notes is not None:
            updates.append("notes = ?")
            params.append(notes)
        if actual_return is not None:
            updates.append("actual_return = ?")
            params.append(actual_return)
        if updates:
            updates.append("annotated_at = datetime('now','localtime')")
            params.extend([run_id, code])
            cur.execute(
                f"UPDATE brick_annotations SET {', '.join(updates)} WHERE run_id = ? AND code = ?",
                params,
            )
            return cur.rowcount > 0
        return False

    def get_annotations(self, run_id: int) -> list[dict]:
        cur = self._cursor()
        cur.execute(
            "SELECT * FROM brick_annotations WHERE run_id = ?", (run_id,),
        )
        return [dict(r) for r in cur.fetchall()]

    def clear_annotation(self, run_id: int, code: str) -> bool:
        cur = self._cursor()
        cur.execute(
            "DELETE FROM brick_annotations WHERE run_id = ? AND code = ?",
            (run_id, code),
        )
        return cur.rowcount > 0

    def get_annotation_stats(self, run_id: int) -> dict:
        cur = self._cursor()
        # 总评分数
        cur.execute("SELECT COUNT(*) FROM brick_rating_results WHERE run_id = ?", (run_id,))
        total = cur.fetchone()[0]
        cur.execute(
            "SELECT is_successful, COUNT(*) FROM brick_annotations WHERE run_id = ? GROUP BY is_successful",
            (run_id,),
        )
        success = fail = 0
        for row in cur.fetchall():
            if row["is_successful"] == 1:
                success = row[1]
            elif row["is_successful"] == 0:
                fail = row[1]
        return {"success": success, "fail": fail, "unmarked": total - success - fail}

    def get_successful_picks(self, limit: int = 100) -> list[dict]:
        cur = self._cursor()
        cur.execute(
            """SELECT a.*, r.code, r.name, r.total, r.grade, r.verdict,
                      ru.name AS run_name, ru.run_date
               FROM brick_annotations a
               JOIN brick_rating_results r ON a.run_id = r.run_id AND a.code = r.code
               JOIN brick_runs ru ON a.run_id = ru.id
               WHERE a.is_successful = 1
               ORDER BY a.annotated_at DESC
               LIMIT ?""",
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]

    def get_kline_by_annotation_status(self, run_id: int, is_successful: bool) -> list[dict]:
        cur = self._cursor()
        cur.execute(
            """SELECT k.* FROM brick_kline_data k
               INNER JOIN brick_annotations a
               ON k.run_id = a.run_id AND k.code = a.code
               WHERE k.run_id = ? AND a.is_successful = ?
               ORDER BY k.code, k.trade_date""",
            (run_id, 1 if is_successful else 0),
        )
        return [dict(r) for r in cur.fetchall()]

    def batch_update_review(self, run_id: int, review_data: list[dict]) -> int:
        count = 0
        cur = self._cursor()
        for item in review_data:
            code = item["code"]
            return_3d = item.get("return_3d")
            return_7d = item.get("return_7d")
            is_successful = item.get("is_successful")

            # 检查是否已有手动标注
            cur.execute(
                "SELECT notes, tags FROM brick_annotations WHERE run_id = ? AND code = ?",
                (run_id, code),
            )
            existing = cur.fetchone()
            if existing and (existing["notes"] or existing["tags"]):
                # 只更新收益率字段
                updates = []
                params = []
                if return_3d is not None:
                    updates.append("return_3d = ?")
                    params.append(return_3d)
                if return_7d is not None:
                    updates.append("return_7d = ?")
                    params.append(return_7d)
                if updates:
                    params.extend([run_id, code])
                    cur.execute(
                        f"UPDATE brick_annotations SET {', '.join(updates)} WHERE run_id = ? AND code = ?",
                        params,
                    )
                count += 1
            else:
                cur.execute(
                    """INSERT INTO brick_annotations (run_id, code, is_successful, return_3d, return_7d)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(run_id, code) DO UPDATE SET
                         is_successful = COALESCE(?, is_successful),
                         return_3d = COALESCE(?, return_3d),
                         return_7d = COALESCE(?, return_7d)""",
                    (run_id, code, is_successful, return_3d, return_7d,
                     is_successful, return_3d, return_7d),
                )
                count += 1
        return count

    def cleanup_data_raw(self, data_dir: Path) -> int:
        count = 0
        for f in data_dir.iterdir():
            if f.is_file() and not f.name.startswith(".") and f.suffix in (".csv", ".json"):
                f.unlink()
                count += 1
        return count
