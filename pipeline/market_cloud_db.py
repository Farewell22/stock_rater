# -*- coding: utf-8 -*-
"""
大盘云图数据库模块

SQLite 持久化存储大盘云图快照数据，支持：
  - 云图快照管理（A股/美股）
  - 板块数据查询
  - 个股数据查询
  - 数据导出

用法：
  with MarketCloudDB() as db:
      db.save_snapshot(data)
      snapshot = db.get_latest_snapshot("A")
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "market_cloud.db"

# ── DDL ──────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS cloud_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    market          TEXT    NOT NULL,
    snapshot_time   TEXT    NOT NULL,
    snapshot_date   TEXT    NOT NULL,
    source          TEXT    NOT NULL DEFAULT '',
    stock_count     INTEGER DEFAULT 0,
    sector_count    INTEGER DEFAULT 0,
    up_count        INTEGER DEFAULT 0,
    down_count      INTEGER DEFAULT 0,
    flat_count      INTEGER DEFAULT 0,
    limit_up_count  INTEGER DEFAULT 0,
    limit_down_count INTEGER DEFAULT 0,
    created_at      TEXT    DEFAULT (datetime('now','localtime')),
    UNIQUE(market, snapshot_time)
);

CREATE TABLE IF NOT EXISTS cloud_sectors (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id     INTEGER NOT NULL,
    sector_name     TEXT    NOT NULL,
    change_pct      REAL    DEFAULT 0.0,
    market_cap      REAL    DEFAULT 0.0,
    stock_count     INTEGER DEFAULT 0,
    up_count        INTEGER DEFAULT 0,
    down_count      INTEGER DEFAULT 0,
    leading_stock   TEXT    DEFAULT '',
    FOREIGN KEY (snapshot_id) REFERENCES cloud_snapshots(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cloud_stocks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id     INTEGER NOT NULL,
    stock_code      TEXT    NOT NULL,
    stock_name      TEXT    DEFAULT '',
    change_pct      REAL    DEFAULT 0.0,
    price           REAL    DEFAULT 0.0,
    market_cap      REAL    DEFAULT 0.0,
    sector_name     TEXT    DEFAULT '',
    FOREIGN KEY (snapshot_id) REFERENCES cloud_snapshots(id) ON DELETE CASCADE
);
"""

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_snapshots_market_date ON cloud_snapshots(market, snapshot_date);
CREATE INDEX IF NOT EXISTS idx_snapshots_market_time ON cloud_snapshots(market, snapshot_time);
CREATE INDEX IF NOT EXISTS idx_sectors_snapshot ON cloud_sectors(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_stocks_snapshot ON cloud_stocks(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_stocks_code ON cloud_stocks(stock_code);
"""

_MIGRATIONS: list[str] = []


class MarketCloudDB:
    """大盘云图 SQLite 数据库管理器。"""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> MarketCloudDB:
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

    # ── 快照管理 ──────────────────────────────────────────

    def save_snapshot(self, data: dict) -> int | None:
        """保存一次云图快照。返回 snapshot_id，如已存在返回 None。

        data 格式:
        {
            "market": "A" | "US",
            "snapshot_time": "2026-05-05 15:30:00",
            "snapshot_date": "2026-05-05",
            "source": "https://...",
            "sectors": [{"name": ..., "change_pct": ..., "market_cap": ..., ...}],
            "stocks": [{"code": ..., "name": ..., "change_pct": ..., "price": ..., ...}],
        }
        """
        market = data["market"]
        snapshot_time = data["snapshot_time"]
        snapshot_date = data["snapshot_date"]
        source = data.get("source", "")

        sectors = data.get("sectors", [])
        stocks = data.get("stocks", [])

        # 统计
        up = sum(1 for s in stocks if s.get("change_pct") and s["change_pct"] > 0)
        down = sum(1 for s in stocks if s.get("change_pct") and s["change_pct"] < 0)
        flat = len(stocks) - up - down
        limit_up = sum(1 for s in stocks if s.get("change_pct") and s["change_pct"] >= 9.9)
        limit_down = sum(1 for s in stocks if s.get("change_pct") and s["change_pct"] <= -9.9)

        try:
            cur = self.conn.execute(
                "INSERT INTO cloud_snapshots "
                "(market, snapshot_time, snapshot_date, source, "
                "stock_count, sector_count, up_count, down_count, flat_count, "
                "limit_up_count, limit_down_count) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (market, snapshot_time, snapshot_date, source,
                 len(stocks), len(sectors), up, down, flat,
                 limit_up, limit_down),
            )
            snapshot_id = cur.lastrowid
        except sqlite3.IntegrityError:
            # 已存在，跳过
            return None

        # 保存板块数据
        if sectors:
            self.conn.executemany(
                "INSERT INTO cloud_sectors "
                "(snapshot_id, sector_name, change_pct, market_cap, "
                "stock_count, up_count, down_count, leading_stock) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(
                    snapshot_id,
                    s.get("name", ""),
                    s.get("change_pct", 0.0),
                    s.get("market_cap", 0.0),
                    s.get("stock_count", 0),
                    s.get("up_count", 0),
                    s.get("down_count", 0),
                    s.get("leading_stock", ""),
                ) for s in sectors],
            )

        # 保存个股数据
        if stocks:
            self.conn.executemany(
                "INSERT INTO cloud_stocks "
                "(snapshot_id, stock_code, stock_name, change_pct, price, "
                "market_cap, sector_name) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(
                    snapshot_id,
                    s.get("code", ""),
                    s.get("name", ""),
                    s.get("change_pct", 0.0),
                    s.get("price", 0.0),
                    s.get("market_cap", 0.0),
                    s.get("sector", ""),
                ) for s in stocks],
            )

        return snapshot_id

    def get_latest_snapshot(self, market: str) -> dict | None:
        """获取最新一次快照。"""
        row = self.conn.execute(
            "SELECT * FROM cloud_snapshots WHERE market = ? "
            "ORDER BY snapshot_time DESC LIMIT 1",
            (market,),
        ).fetchone()
        return dict(row) if row else None

    def get_snapshot_by_id(self, snapshot_id: int) -> dict | None:
        """按 ID 获取快照。"""
        row = self.conn.execute(
            "SELECT * FROM cloud_snapshots WHERE id = ?", (snapshot_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_snapshots(self, market: str, limit: int = 30) -> list[dict]:
        """列出最近的快照。"""
        rows = self.conn.execute(
            "SELECT * FROM cloud_snapshots WHERE market = ? "
            "ORDER BY snapshot_time DESC LIMIT ?",
            (market, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_snapshots_by_date(self, market: str, date: str) -> list[dict]:
        """按日期查询快照。"""
        rows = self.conn.execute(
            "SELECT * FROM cloud_snapshots "
            "WHERE market = ? AND snapshot_date = ? "
            "ORDER BY snapshot_time",
            (market, date),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_snapshots_since(self, market: str, days: int = 7) -> list[dict]:
        """获取最近N天内的快照列表（用于板块趋势分析）。"""
        rows = self.conn.execute(
            "SELECT * FROM cloud_snapshots "
            "WHERE market = ? AND snapshot_date >= date('now', '-' || ? || ' days') "
            "ORDER BY snapshot_date, snapshot_time",
            (market, days),
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_snapshot(self, snapshot_id: int) -> bool:
        """删除快照及关联数据（级联删除）。"""
        cur = self.conn.execute(
            "DELETE FROM cloud_snapshots WHERE id = ?", (snapshot_id,)
        )
        return cur.rowcount > 0

    # ── 板块数据 ──────────────────────────────────────────

    def get_sectors(self, snapshot_id: int) -> list[dict]:
        """获取快照的板块数据，按涨跌幅降序。"""
        rows = self.conn.execute(
            "SELECT * FROM cloud_sectors WHERE snapshot_id = ? "
            "ORDER BY change_pct DESC",
            (snapshot_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── 个股数据 ──────────────────────────────────────────

    def get_stocks(self, snapshot_id: int, limit: int = 0) -> list[dict]:
        """获取快照的个股数据，按涨跌幅降序。"""
        sql = (
            "SELECT * FROM cloud_stocks WHERE snapshot_id = ? "
            "ORDER BY change_pct DESC"
        )
        if limit > 0:
            sql += f" LIMIT {limit}"
        rows = self.conn.execute(sql, (snapshot_id,)).fetchall()
        return [dict(r) for r in rows]

    def get_stocks_by_sector(self, snapshot_id: int,
                              sector_name: str) -> list[dict]:
        """获取某板块的个股数据。"""
        rows = self.conn.execute(
            "SELECT * FROM cloud_stocks "
            "WHERE snapshot_id = ? AND sector_name = ? "
            "ORDER BY change_pct DESC",
            (snapshot_id, sector_name),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── 导出 ──────────────────────────────────────────────

    def export_data(self, market: str, start_date: str,
                    end_date: str) -> list[dict]:
        """导出时间段内的板块数据（用于 CSV/XLSX 导出）。"""
        rows = self.conn.execute(
            "SELECT s.snapshot_date, s.snapshot_time, "
            "  sec.sector_name, sec.change_pct, sec.market_cap, "
            "  sec.stock_count, sec.up_count, sec.down_count, sec.leading_stock "
            "FROM cloud_snapshots s "
            "JOIN cloud_sectors sec ON sec.snapshot_id = s.id "
            "WHERE s.market = ? AND s.snapshot_date BETWEEN ? AND ? "
            "ORDER BY s.snapshot_date, s.snapshot_time, sec.change_pct DESC",
            (market, start_date, end_date),
        ).fetchall()
        return [dict(r) for r in rows]

    def export_stocks_data(self, market: str, start_date: str,
                           end_date: str) -> list[dict]:
        """导出时间段内的个股数据。"""
        rows = self.conn.execute(
            "SELECT s.snapshot_date, s.snapshot_time, "
            "  st.stock_code, st.stock_name, st.change_pct, "
            "  st.price, st.market_cap, st.sector_name "
            "FROM cloud_snapshots s "
            "JOIN cloud_stocks st ON st.snapshot_id = s.id "
            "WHERE s.market = ? AND s.snapshot_date BETWEEN ? AND ? "
            "ORDER BY s.snapshot_date, st.change_pct DESC",
            (market, start_date, end_date),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── 清理 ──────────────────────────────────────────────

    def cleanup_old(self, days: int = 365) -> int:
        """清理超过指定天数的快照，返回删除数量。"""
        cur = self.conn.execute(
            "DELETE FROM cloud_snapshots "
            "WHERE snapshot_date < date('now', '-' || ? || ' days')",
            (days,),
        )
        return cur.rowcount
