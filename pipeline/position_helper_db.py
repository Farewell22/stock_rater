# -*- coding: utf-8 -*-
"""
Stock_rater 持仓助手数据库模块

SQLite 持久化存储持仓助手数据，支持：
  - 持仓池管理（增删改查）
  - 交易记录（买入/卖出）
  - 清仓历史（盈亏统计）
  - 分析运行记录
  - 止盈止损检测结果
  - 通知发送日志

用法：
  with PositionHelperDB() as db:
      db.add_pool_stock("000423", "东阿阿胶", shares=1000, avg_cost=35.5, hold_type="heavy")
      db.add_transaction("000423", "buy", 36.0, 500, "2024-01-15")
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "position_helper.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
-- 持仓池
CREATE TABLE IF NOT EXISTS ph_positions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL UNIQUE,
    name        TEXT    DEFAULT '',
    shares      INTEGER NOT NULL DEFAULT 0,
    avg_cost    REAL    NOT NULL DEFAULT 0.0,
    hold_type   TEXT    NOT NULL DEFAULT 'heavy',
    added_at    TEXT    DEFAULT (datetime('now','localtime')),
    is_active   INTEGER DEFAULT 1,
    buy_date    TEXT    DEFAULT '',
    notes       TEXT    DEFAULT ''
);

-- 交易记录
CREATE TABLE IF NOT EXISTS ph_transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT    NOT NULL,
    name            TEXT    DEFAULT '',
    trans_type      TEXT    NOT NULL,
    price           REAL    NOT NULL,
    shares          INTEGER NOT NULL,
    amount          REAL    NOT NULL,
    trans_date      TEXT    NOT NULL,
    notes           TEXT    DEFAULT '',
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

-- 清仓历史
CREATE TABLE IF NOT EXISTS ph_closed_positions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT    NOT NULL,
    name                TEXT    DEFAULT '',
    hold_type           TEXT    NOT NULL,
    first_buy_date      TEXT    NOT NULL,
    close_date          TEXT    NOT NULL,
    hold_days           INTEGER NOT NULL,
    total_shares        INTEGER NOT NULL,
    total_buy_amount    REAL    NOT NULL,
    total_sell_amount   REAL    NOT NULL,
    profit_loss         REAL    NOT NULL,
    profit_loss_pct     REAL    NOT NULL,
    trans_count         INTEGER NOT NULL,
    notes               TEXT    DEFAULT '',
    closed_at           TEXT    DEFAULT (datetime('now','localtime'))
);

-- 分析运行记录
CREATE TABLE IF NOT EXISTS ph_analysis_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date        TEXT    NOT NULL,
    run_time        TEXT    NOT NULL,
    pool_size       INTEGER NOT NULL DEFAULT 0,
    alert_count     INTEGER DEFAULT 0,
    config_json     TEXT    DEFAULT '{}',
    summary_json    TEXT    DEFAULT '{}',
    status          TEXT    DEFAULT 'success',
    error_msg       TEXT    DEFAULT '',
    created_at      TEXT    DEFAULT (datetime('now','localtime'))
);

-- 分析结果
CREATE TABLE IF NOT EXISTS ph_analysis_results (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_run_id    INTEGER NOT NULL,
    code               TEXT    NOT NULL,
    name               TEXT    DEFAULT '',
    shares             INTEGER NOT NULL DEFAULT 0,
    avg_cost           REAL    NOT NULL DEFAULT 0.0,
    current_price      REAL    DEFAULT 0.0,
    change_pct         REAL    DEFAULT 0.0,
    market_value       REAL    DEFAULT 0.0,
    profit_loss        REAL    DEFAULT 0.0,
    hold_type          TEXT    NOT NULL,
    zxdq               REAL    DEFAULT 0.0,
    zxdkx              REAL    DEFAULT 0.0,
    dd_stop_loss       INTEGER DEFAULT 0,
    profit_take_alert  INTEGER DEFAULT 0,
    below_zxdq         INTEGER DEFAULT 0,
    below_zxdkx        INTEGER DEFAULT 0,
    zxdkx_confirm_bars INTEGER DEFAULT 0,
    candle_patterns    TEXT    DEFAULT '',
    alert_level        TEXT    DEFAULT 'none',
    alert_reason       TEXT    DEFAULT '',
    action_suggestion  TEXT    DEFAULT '',
    FOREIGN KEY (analysis_run_id) REFERENCES ph_analysis_runs(id) ON DELETE CASCADE,
    UNIQUE(analysis_run_id, code)
);

-- 通知日志
CREATE TABLE IF NOT EXISTS ph_notify_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_run_id   INTEGER NOT NULL,
    channel           TEXT    NOT NULL,
    channel_name      TEXT    DEFAULT '',
    title             TEXT    NOT NULL,
    content_summary   TEXT    DEFAULT '',
    success           INTEGER DEFAULT 0,
    sent_at           TEXT    DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (analysis_run_id) REFERENCES ph_analysis_runs(id) ON DELETE CASCADE
);
"""

_MIGRATIONS: list[str] = [
    "ALTER TABLE ph_analysis_results ADD COLUMN trend_status TEXT DEFAULT 'consolidation'",
    "ALTER TABLE ph_analysis_results ADD COLUMN pattern_suggestion TEXT DEFAULT ''",
    # v1.1: 砖型图持仓建议
    "ALTER TABLE ph_positions ADD COLUMN buy_date TEXT DEFAULT ''",
    "ALTER TABLE ph_analysis_results ADD COLUMN brick_trend TEXT DEFAULT ''",
    "ALTER TABLE ph_analysis_results ADD COLUMN brick_suggestion TEXT DEFAULT ''",
]

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_ph_pos_code ON ph_positions(code);
CREATE INDEX IF NOT EXISTS idx_ph_pos_active ON ph_positions(is_active);
CREATE INDEX IF NOT EXISTS idx_ph_trans_code ON ph_transactions(code);
CREATE INDEX IF NOT EXISTS idx_ph_trans_date ON ph_transactions(trans_date);
CREATE INDEX IF NOT EXISTS idx_ph_closed_code ON ph_closed_positions(code);
CREATE INDEX IF NOT EXISTS idx_ph_closed_date ON ph_closed_positions(close_date);
CREATE INDEX IF NOT EXISTS idx_ph_runs_date ON ph_analysis_runs(run_date);
CREATE INDEX IF NOT EXISTS idx_ph_results_run ON ph_analysis_results(analysis_run_id);
CREATE INDEX IF NOT EXISTS idx_ph_results_code ON ph_analysis_results(code);
CREATE INDEX IF NOT EXISTS idx_ph_results_alert ON ph_analysis_results(alert_level);
CREATE INDEX IF NOT EXISTS idx_ph_notify_run ON ph_notify_log(analysis_run_id);
"""


class PositionHelperDB:
    """SQLite database manager for position helper."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> PositionHelperDB:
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

    # ── 持仓池管理 ──────────────────────────────────────

    def add_pool_stock(self, code: str, name: str = "", shares: int = 0,
                       avg_cost: float = 0.0, hold_type: str = "heavy",
                       notes: str = "", buy_date: str = "") -> int:
        """添加持仓到池，返回 id。如已存在则更新并激活。

        Args:
            buy_date: 实际买入日期 YYYY-MM-DD，为空时自动设为今天
        """
        buy_date = buy_date or datetime.now().strftime("%Y-%m-%d")
        cur = self.conn.execute(
            "INSERT INTO ph_positions (code, name, shares, avg_cost, hold_type, notes, buy_date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET "
            "name=excluded.name, shares=excluded.shares, avg_cost=excluded.avg_cost, "
            "hold_type=excluded.hold_type, notes=excluded.notes, buy_date=excluded.buy_date, "
            "is_active=1",
            (code, name, shares, avg_cost, hold_type, notes, buy_date),
        )
        # 同时添加一笔交易记录
        if shares > 0 and avg_cost > 0:
            self.conn.execute(
                "INSERT INTO ph_transactions (code, name, trans_type, price, shares, amount, trans_date) "
                "VALUES (?, ?, 'buy', ?, ?, ?, ?)",
                (code, name, avg_cost, shares, avg_cost * shares, buy_date),
            )
        return cur.lastrowid

    def update_position(self, code: str, shares: int | None = None,
                        avg_cost: float | None = None, hold_type: str | None = None,
                        notes: str | None = None) -> bool:
        """更新持仓信息（仅更新提供的字段）。"""
        updates = []
        params: list[Any] = []
        if shares is not None:
            updates.append("shares = ?")
            params.append(shares)
        if avg_cost is not None:
            updates.append("avg_cost = ?")
            params.append(avg_cost)
        if hold_type is not None:
            updates.append("hold_type = ?")
            params.append(hold_type)
        if notes is not None:
            updates.append("notes = ?")
            params.append(notes)
        if not updates:
            return False
        params.append(code)
        cur = self.conn.execute(
            f"UPDATE ph_positions SET {', '.join(updates)} WHERE code = ?",
            params,
        )
        return cur.rowcount > 0

    def remove_pool_stock(self, code: str) -> bool:
        """软删除（停用）持仓。"""
        cur = self.conn.execute(
            "UPDATE ph_positions SET is_active = 0 WHERE code = ?", (code,)
        )
        return cur.rowcount > 0

    def list_pool_stocks(self, hold_type: str | None = None) -> list[dict]:
        """列出活跃的持仓。"""
        if hold_type:
            rows = self.conn.execute(
                "SELECT * FROM ph_positions WHERE is_active = 1 AND hold_type = ? "
                "ORDER BY id",
                (hold_type,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM ph_positions WHERE is_active = 1 ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_position(self, code: str) -> dict | None:
        """获取单个持仓详情。"""
        row = self.conn.execute(
            "SELECT * FROM ph_positions WHERE code = ? AND is_active = 1", (code,)
        ).fetchone()
        return dict(row) if row else None

    def get_active_pool_codes(self) -> list[str]:
        """获取所有活跃股票代码。"""
        rows = self.conn.execute(
            "SELECT code FROM ph_positions WHERE is_active = 1 ORDER BY id"
        ).fetchall()
        return [r["code"] for r in rows]

    # ── 交易记录 ──────────────────────────────────────────

    def add_transaction(self, code: str, name: str, trans_type: str,
                        price: float, shares: int, trans_date: str,
                        notes: str = "") -> dict:
        """添加交易记录，更新持仓，返回结果（含是否触发清仓）。"""
        amount = price * shares

        # 插入交易记录
        self.conn.execute(
            "INSERT INTO ph_transactions (code, name, trans_type, price, shares, amount, trans_date, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (code, name, trans_type, price, shares, amount, trans_date, notes),
        )

        # 获取当前持仓
        pos = self.get_position(code)
        if not pos:
            # 如果持仓不存在，创建新持仓
            self.conn.execute(
                "INSERT INTO ph_positions (code, name, shares, avg_cost, hold_type) "
                "VALUES (?, ?, ?, ?, 'heavy')",
                (code, name, shares, price),
            )
            new_shares = shares
            new_avg_cost = price
        else:
            old_shares = pos["shares"]
            old_avg_cost = pos["avg_cost"]

            if trans_type == "buy":
                # 买入：更新数量和平均成本
                new_shares = old_shares + shares
                new_avg_cost = (old_avg_cost * old_shares + price * shares) / new_shares
            else:  # sell
                # 卖出：减少数量，平均成本不变
                new_shares = old_shares - shares
                new_avg_cost = old_avg_cost

            # 更新持仓
            self.conn.execute(
                "UPDATE ph_positions SET shares = ?, avg_cost = ? WHERE code = ?",
                (new_shares, new_avg_cost, code),
            )

        # 检查是否清仓
        if new_shares <= 0:
            self._close_position(code, trans_date)
            return {"closed": True, "shares": 0, "avg_cost": new_avg_cost}

        return {"closed": False, "shares": new_shares, "avg_cost": new_avg_cost}

    def _close_position(self, code: str, close_date: str) -> None:
        """内部方法：清仓处理，汇总交易记录到历史表。"""
        # 获取所有交易记录
        trans = self.conn.execute(
            "SELECT * FROM ph_transactions WHERE code = ? ORDER BY trans_date", (code,)
        ).fetchall()

        if not trans:
            return

        # 获取持仓信息
        pos = self.get_position(code)
        hold_type = pos["hold_type"] if pos else "heavy"

        # 计算汇总数据
        total_buy_amount = sum(t["amount"] for t in trans if t["trans_type"] == "buy")
        total_sell_amount = sum(t["amount"] for t in trans if t["trans_type"] == "sell")
        profit_loss = total_sell_amount - total_buy_amount
        profit_loss_pct = (profit_loss / total_buy_amount * 100) if total_buy_amount > 0 else 0

        # 首次买入日期
        first_buy_date = min(t["trans_date"] for t in trans if t["trans_type"] == "buy")

        # 计算持仓天数
        try:
            d1 = datetime.strptime(first_buy_date, "%Y-%m-%d")
            d2 = datetime.strptime(close_date, "%Y-%m-%d")
            hold_days = (d2 - d1).days
        except Exception:
            hold_days = 0

        # 总交易股数
        total_shares = sum(t["shares"] for t in trans)

        # 插入清仓记录
        self.conn.execute(
            "INSERT INTO ph_closed_positions "
            "(code, name, hold_type, first_buy_date, close_date, hold_days, "
            "total_shares, total_buy_amount, total_sell_amount, "
            "profit_loss, profit_loss_pct, trans_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (code, trans[0]["name"], hold_type, first_buy_date, close_date,
             hold_days, total_shares, total_buy_amount, total_sell_amount,
             profit_loss, profit_loss_pct, len(trans)),
        )

        # 停用持仓
        self.conn.execute(
            "UPDATE ph_positions SET is_active = 0 WHERE code = ?", (code,)
        )

    def list_transactions(self, code: str | None = None,
                          limit: int = 100) -> list[dict]:
        """列出交易记录。"""
        if code:
            rows = self.conn.execute(
                "SELECT * FROM ph_transactions WHERE code = ? "
                "ORDER BY trans_date DESC LIMIT ?",
                (code, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM ph_transactions ORDER BY trans_date DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_earliest_buy_dates(self, codes: list[str] | None = None) -> dict[str, str]:
        """批量获取每只股票的最早买入日期。

        Args:
            codes: 股票代码列表，None 则查询所有

        Returns:
            {code: earliest_buy_date} 映射
        """
        if codes:
            placeholders = ",".join("?" for _ in codes)
            rows = self.conn.execute(
                f"SELECT code, MIN(trans_date) as buy_date FROM ph_transactions "
                f"WHERE code IN ({placeholders}) AND trans_type = 'buy' "
                f"GROUP BY code",
                codes,
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT code, MIN(trans_date) as buy_date FROM ph_transactions "
                "WHERE trans_type = 'buy' GROUP BY code"
            ).fetchall()
        return {r["code"]: r["buy_date"] for r in rows}

    # ── 清仓历史 ──────────────────────────────────────────

    def list_closed_positions(self, limit: int = 50) -> list[dict]:
        """列出清仓历史。"""
        rows = self.conn.execute(
            "SELECT * FROM ph_closed_positions ORDER BY closed_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_closed_position_stats(self) -> dict:
        """获取清仓统计：总盈亏、按持仓方式统计。"""
        total = self.conn.execute(
            "SELECT COUNT(*) as count, "
            "SUM(profit_loss) as total_pl, SUM(profit_loss_pct) as total_pl_pct "
            "FROM ph_closed_positions"
        ).fetchone()

        by_type = self.conn.execute(
            "SELECT hold_type, COUNT(*) as count, "
            "SUM(profit_loss) as total_pl, "
            "SUM(CASE WHEN profit_loss > 0 THEN 1 ELSE 0 END) as win_count "
            "FROM ph_closed_positions GROUP BY hold_type"
        ).fetchall()

        return {
            "total": dict(total) if total else {},
            "by_type": [dict(r) for r in by_type],
        }

    # ── 分析运行 ──────────────────────────────────────────

    def create_ph_analysis_run(self, pool_size: int, config: dict,
                                summary: dict, status: str = "success",
                                error_msg: str = "") -> int:
        """创建分析运行记录，返回 run_id。"""
        now = datetime.now()
        cur = self.conn.execute(
            "INSERT INTO ph_analysis_runs "
            "(run_date, run_time, pool_size, alert_count, "
            "config_json, summary_json, status, error_msg) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now.strftime("%Y-%m-%d"), now.strftime("%H:%M"),
             pool_size, summary.get("alert_count", 0),
             json.dumps(config, ensure_ascii=False),
             json.dumps(summary, ensure_ascii=False),
             status, error_msg),
        )
        return cur.lastrowid

    def update_ph_analysis_run(self, run_id: int, **kwargs) -> None:
        """更新运行记录字段。"""
        sets = []
        params: list[Any] = []
        for key in ("alert_count", "status", "error_msg", "summary_json"):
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
            f"UPDATE ph_analysis_runs SET {', '.join(sets)} WHERE id = ?", params
        )

    def list_ph_analysis_runs(self, limit: int = 30) -> list[dict]:
        """列出最近的分析运行。"""
        rows = self.conn.execute(
            "SELECT * FROM ph_analysis_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["config_json"] = json.loads(d.get("config_json", "{}"))
            d["summary_json"] = json.loads(d.get("summary_json", "{}"))
            result.append(d)
        return result

    def get_ph_analysis_run(self, run_id: int) -> dict | None:
        """获取单次运行详情。"""
        row = self.conn.execute(
            "SELECT * FROM ph_analysis_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["config_json"] = json.loads(d.get("config_json", "{}"))
        d["summary_json"] = json.loads(d.get("summary_json", "{}"))
        return d

    def delete_ph_analysis_run(self, run_id: int) -> bool:
        """删除一次分析运行及其关联数据（级联删除）。"""
        cur = self.conn.execute(
            "DELETE FROM ph_analysis_runs WHERE id = ?", (run_id,)
        )
        return cur.rowcount > 0

    # ── 分析结果 ──────────────────────────────────────────

    def save_ph_analysis_results(self, run_id: int, results: list[dict]) -> None:
        """批量保存分析结果。"""
        self.conn.executemany(
            "INSERT OR REPLACE INTO ph_analysis_results "
            "(analysis_run_id, code, name, shares, avg_cost, current_price, "
            "change_pct, market_value, profit_loss, hold_type, "
            "zxdq, zxdkx, dd_stop_loss, profit_take_alert, "
            "below_zxdq, below_zxdkx, zxdkx_confirm_bars, candle_patterns, "
            "trend_status, pattern_suggestion, "
            "alert_level, alert_reason, action_suggestion, "
            "brick_trend, brick_suggestion) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(
                run_id, r["code"], r.get("name", ""),
                r.get("shares", 0), r.get("avg_cost", 0.0),
                r.get("current_price", 0.0), r.get("change_pct", 0.0),
                r.get("market_value", 0.0), r.get("profit_loss", 0.0),
                r.get("hold_type", ""),
                r.get("zxdq", 0.0), r.get("zxdkx", 0.0),
                r.get("dd_stop_loss", 0), r.get("profit_take_alert", 0),
                r.get("below_zxdq", 0), r.get("below_zxdkx", 0),
                r.get("zxdkx_confirm_bars", 0),
                r.get("candle_patterns", ""),
                r.get("trend_status", "consolidation"),
                r.get("pattern_suggestion", ""),
                r.get("alert_level", "none"),
                r.get("alert_reason", ""),
                r.get("action_suggestion", ""),
                r.get("brick_trend", ""),
                r.get("brick_suggestion", ""),
            ) for r in results],
        )

    def get_ph_analysis_results(self, run_id: int) -> list[dict]:
        """获取某次运行的全部结果，按告警级别排序。"""
        rows = self.conn.execute(
            "SELECT * FROM ph_analysis_results WHERE analysis_run_id = ? "
            "ORDER BY CASE alert_level "
            "  WHEN 'urgent' THEN 0 "
            "  WHEN 'warning' THEN 1 "
            "  WHEN 'info' THEN 2 "
            "  ELSE 3 END, code",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_stock_analysis_history(self, code: str, days: int = 60) -> list[dict]:
        """获取某股票的历史分析结果。"""
        rows = self.conn.execute(
            "SELECT ar.*, arun.run_date, arun.run_time "
            "FROM ph_analysis_results ar "
            "JOIN ph_analysis_runs arun ON ar.analysis_run_id = arun.id "
            "WHERE ar.code = ? "
            "ORDER BY arun.run_date DESC LIMIT ?",
            (code, days),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_latest_results(self) -> list[dict]:
        """获取最新一次运行的所有结果。"""
        latest = self.conn.execute(
            "SELECT id FROM ph_analysis_runs WHERE status = 'success' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if latest is None:
            return []
        return self.get_ph_analysis_results(latest["id"])

    # ── 通知日志 ──────────────────────────────────────────

    def save_notify_log(self, run_id: int, channel: str,
                        channel_name: str, title: str,
                        content_summary: str, success: bool) -> None:
        """记录通知发送日志。"""
        self.conn.execute(
            "INSERT INTO ph_notify_log "
            "(analysis_run_id, channel, channel_name, title, content_summary, success) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, channel, channel_name, title,
             content_summary[:200] if content_summary else "",
             1 if success else 0),
        )
