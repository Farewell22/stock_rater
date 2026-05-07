# -*- coding: utf-8 -*-
"""
回测数据库模块

提供回测结果的 SQLite 持久化存储。
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Any

from pipeline.backtest.portfolio import TradeRecord, DailyValue
from pipeline.backtest.engine import BacktestConfig, BacktestResult

logger = logging.getLogger("backtest.db")

# 数据库路径
DB_PATH = Path(__file__).parent.parent.parent / "data" / "backtest.db"


@contextmanager
def get_conn():
    """获取数据库连接"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """初始化数据库表"""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS backtest_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT UNIQUE NOT NULL,
                run_time TEXT NOT NULL,
                config_json TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                initial_capital REAL NOT NULL,
                final_capital REAL NOT NULL,
                total_return REAL NOT NULL,
                annualized_return REAL NOT NULL,
                max_drawdown REAL NOT NULL,
                sharpe_ratio REAL NOT NULL,
                win_rate REAL NOT NULL,
                total_trades INTEGER NOT NULL,
                winning_trades INTEGER NOT NULL,
                losing_trades INTEGER NOT NULL,
                summary_json TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS backtest_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                code TEXT NOT NULL,
                buy_date TEXT NOT NULL,
                sell_date TEXT NOT NULL,
                buy_price REAL NOT NULL,
                sell_price REAL NOT NULL,
                shares INTEGER NOT NULL,
                pnl REAL NOT NULL,
                pnl_pct REAL NOT NULL,
                hold_days INTEGER NOT NULL,
                sell_reason TEXT NOT NULL,
                buy_score_data TEXT,
                FOREIGN KEY (run_id) REFERENCES backtest_runs(run_id)
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_backtest_trades_run_id ON backtest_trades(run_id)
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS backtest_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                date TEXT NOT NULL,
                cash REAL NOT NULL,
                positions_value REAL NOT NULL,
                total_value REAL NOT NULL,
                FOREIGN KEY (run_id) REFERENCES backtest_runs(run_id)
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_backtest_daily_run_id ON backtest_daily(run_id)
        """)

    logger.info("回测数据库初始化完成: %s", DB_PATH)


def save_backtest(
    run_id: str,
    result: BacktestResult,
    metrics: Dict[str, Any],
) -> None:
    """保存回测结果

    Args:
        run_id: 回测唯一标识（如时间戳）
        result: 回测结果
        metrics: 绩效指标字典
    """
    init_db()

    with get_conn() as conn:
        # 保存回测运行记录
        config_json = json.dumps({
            "start_date": result.config.start_date,
            "end_date": result.config.end_date,
            "initial_capital": result.config.initial_capital,
            "max_positions": result.config.max_positions,
            "position_size_pct": result.config.position_size_pct,
            "commission_rate": result.config.commission_rate,
            "slippage_pct": result.config.slippage_pct,
            "stop_loss_type": result.config.stop_loss_type,
            "stop_loss_pct": result.config.stop_loss_pct,
            "take_profit_type": result.config.take_profit_type,
            "take_profit_pct": result.config.take_profit_pct,
            "min_hold_days": result.config.min_hold_days,
            "max_hold_days": result.config.max_hold_days,
        }, ensure_ascii=False)

        summary_json = json.dumps(metrics, ensure_ascii=False)

        conn.execute("""
            INSERT OR REPLACE INTO backtest_runs
            (run_id, run_time, config_json, start_date, end_date, initial_capital,
             final_capital, total_return, annualized_return, max_drawdown,
             sharpe_ratio, win_rate, total_trades, winning_trades, losing_trades, summary_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            run_id,
            datetime.now().isoformat(),
            config_json,
            result.start_date,
            result.end_date,
            result.config.initial_capital,
            result.final_capital,
            metrics.get("total_return", 0),
            metrics.get("annualized_return", 0),
            metrics.get("max_drawdown", 0),
            metrics.get("sharpe_ratio", 0),
            metrics.get("win_rate", 0),
            len(result.trades),
            metrics.get("winning_trades", 0),
            metrics.get("losing_trades", 0),
            summary_json,
        ))

        # 删除旧的交易和每日数据（如果是覆盖）
        conn.execute("DELETE FROM backtest_trades WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM backtest_daily WHERE run_id = ?", (run_id,))

        # 保存交易记录
        for trade in result.trades:
            score_json = json.dumps(trade.buy_score_data, ensure_ascii=False)
            conn.execute("""
                INSERT INTO backtest_trades
                (run_id, code, buy_date, sell_date, buy_price, sell_price,
                 shares, pnl, pnl_pct, hold_days, sell_reason, buy_score_data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                run_id, trade.code, trade.buy_date, trade.sell_date,
                trade.buy_price, trade.sell_price, trade.shares,
                trade.pnl, trade.pnl_pct, trade.hold_days,
                trade.sell_reason, score_json,
            ))

        # 保存每日净值
        for daily in result.daily_values:
            conn.execute("""
                INSERT INTO backtest_daily
                (run_id, date, cash, positions_value, total_value)
                VALUES (?, ?, ?, ?, ?)
            """, (run_id, daily.date, daily.cash, daily.positions_value, daily.total_value))

    logger.info("回测结果已保存: run_id=%s", run_id)


def load_backtest(run_id: str) -> Optional[Dict[str, Any]]:
    """加载回测结果

    Args:
        run_id: 回测唯一标识

    Returns:
        包含 run, trades, daily_values 的字典，不存在返回 None
    """
    with get_conn() as conn:
        # 加载回测运行记录
        row = conn.execute(
            "SELECT * FROM backtest_runs WHERE run_id = ?",
            (run_id,)
        ).fetchone()

        if not row:
            return None

        run = {
            "run_id": row["run_id"],
            "run_time": row["run_time"],
            "config": json.loads(row["config_json"]),
            "start_date": row["start_date"],
            "end_date": row["end_date"],
            "initial_capital": row["initial_capital"],
            "final_capital": row["final_capital"],
            "total_return": row["total_return"],
            "annualized_return": row["annualized_return"],
            "max_drawdown": row["max_drawdown"],
            "sharpe_ratio": row["sharpe_ratio"],
            "win_rate": row["win_rate"],
            "total_trades": row["total_trades"],
            "winning_trades": row["winning_trades"],
            "losing_trades": row["losing_trades"],
            "summary": json.loads(row["summary_json"]) if row["summary_json"] else {},
        }

        # 加载交易记录
        trades_rows = conn.execute(
            "SELECT * FROM backtest_trades WHERE run_id = ? ORDER BY sell_date",
            (run_id,)
        ).fetchall()

        trades = []
        for r in trades_rows:
            trades.append({
                "code": r["code"],
                "buy_date": r["buy_date"],
                "sell_date": r["sell_date"],
                "buy_price": r["buy_price"],
                "sell_price": r["sell_price"],
                "shares": r["shares"],
                "pnl": r["pnl"],
                "pnl_pct": r["pnl_pct"],
                "hold_days": r["hold_days"],
                "sell_reason": r["sell_reason"],
                "buy_score_data": json.loads(r["buy_score_data"]) if r["buy_score_data"] else {},
            })

        # 加载每日净值
        daily_rows = conn.execute(
            "SELECT * FROM backtest_daily WHERE run_id = ? ORDER BY date",
            (run_id,)
        ).fetchall()

        daily_values = []
        for r in daily_rows:
            daily_values.append({
                "date": r["date"],
                "cash": r["cash"],
                "positions_value": r["positions_value"],
                "total_value": r["total_value"],
            })

        return {
            "run": run,
            "trades": trades,
            "daily_values": daily_values,
        }


def list_backtest_runs(limit: int = 50) -> List[Dict[str, Any]]:
    """列出回测记录

    Args:
        limit: 最大返回数量

    Returns:
        回测记录列表
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT run_id, run_time, start_date, end_date,
                   initial_capital, final_capital, total_return,
                   max_drawdown, sharpe_ratio, win_rate, total_trades
            FROM backtest_runs
            ORDER BY run_time DESC
            LIMIT ?
        """, (limit,)).fetchall()

        results = []
        for r in rows:
            results.append({
                "run_id": r["run_id"],
                "run_time": r["run_time"],
                "start_date": r["start_date"],
                "end_date": r["end_date"],
                "initial_capital": r["initial_capital"],
                "final_capital": r["final_capital"],
                "total_return": r["total_return"],
                "max_drawdown": r["max_drawdown"],
                "sharpe_ratio": r["sharpe_ratio"],
                "win_rate": r["win_rate"],
                "total_trades": r["total_trades"],
            })

        return results


def delete_backtest(run_id: str) -> bool:
    """删除回测记录

    Args:
        run_id: 回测唯一标识

    Returns:
        是否成功删除
    """
    with get_conn() as conn:
        conn.execute("DELETE FROM backtest_trades WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM backtest_daily WHERE run_id = ?", (run_id,))
        cursor = conn.execute("DELETE FROM backtest_runs WHERE run_id = ?", (run_id,))
        return cursor.rowcount > 0
