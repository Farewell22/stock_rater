# -*- coding: utf-8 -*-
"""
Stock_rater 长期股票池监控模块

功能：
  - 股票池管理（增删查、导入）
  - 每日自动评分监控
  - 触发通知（B1/B2信号）

用法：
  python -m pipeline.monitor pool list
  python -m pipeline.monitor pool add 000423 "东阿阿胶"
  python -m pipeline.monitor pool remove 000423
  python -m pipeline.monitor pool import ./my_stocks.txt
  python -m pipeline.monitor run
  python -m pipeline.monitor schedule
  python -m pipeline.monitor history runs
  python -m pipeline.monitor history run 1 --signal B1
  python -m pipeline.monitor history stock 000423
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import asdict
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from pipeline.monitor_db import MonitorDB
from pipeline.notify.factory import NotifierFactory

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "stock_monitor.yaml"
_DEFAULT_TEMP_DIR = _PROJECT_ROOT / "data" / "monitor_raw"

logger = logging.getLogger(__name__)


def _load_config(config_path: Path | None = None) -> dict:
    """加载监控配置。"""
    path = config_path or _DEFAULT_CONFIG_PATH
    if not path.exists():
        print(f"[错误] 配置文件不存在: {path}")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _get_pool_stocks_with_names(db: MonitorDB) -> list[tuple[str, str]]:
    """从数据库获取活跃股票列表 [(code, name), ...]。"""
    stocks = db.list_pool_stocks()
    return [(s["code"], s["name"]) for s in stocks]


# ── 股票池管理 ──────────────────────────────────────────

def cmd_pool_add(args) -> None:
    """添加股票到池。"""
    with MonitorDB() as db:
        db.add_pool_stock(args.code, args.name or "", args.tags or "")
        print(f"已添加: {args.code} {args.name or ''}")


def cmd_pool_remove(args) -> None:
    """移除股票（软删除）。"""
    with MonitorDB() as db:
        if db.remove_pool_stock(args.code):
            print(f"已移除: {args.code}")
        else:
            print(f"未找到: {args.code}")


def cmd_pool_list(args) -> None:
    """列出池中股票。"""
    with MonitorDB() as db:
        stocks = db.list_pool_stocks(tag=args.tag)
        if not stocks:
            print("股票池为空")
            return
        print(f"共 {len(stocks)} 只股票：")
        print("-" * 50)
        for s in stocks:
            tags = f" [{s['tags']}]" if s["tags"] else ""
            print(f"  {s['code']}  {s['name']}{tags}")
            if s.get("notes"):
                print(f"         备注: {s['notes']}")


def cmd_pool_import(args) -> None:
    """从文件导入股票列表。"""
    file_path = Path(args.file)
    if not file_path.exists():
        print(f"[错误] 文件不存在: {file_path}")
        sys.exit(1)

    stocks: list[tuple[str, str]] = []
    for line in file_path.read_text(encoding="utf-8").strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) >= 2:
            stocks.append((parts[0], parts[1]))
        elif len(parts) == 1:
            stocks.append((parts[0], ""))

    if not stocks:
        print("未解析到股票代码")
        return

    with MonitorDB() as db:
        count = db.add_pool_stocks_batch(stocks)
        print(f"已导入 {count}/{len(stocks)} 只股票")


# ── 监控运行 ──────────────────────────────────────────

def run_daily_cycle(config: dict) -> dict:
    """执行一次完整的监控循环。

    流程: 读池 → 下载K线 → 评分 → 保存 → 通知 → 清理
    """
    from pipeline.fetch_kline import main as fetch_kline
    from pipeline.stock_rater import run_rating

    temp_dir = Path(config.get("temp_dir", str(_DEFAULT_TEMP_DIR)))
    temp_dir.mkdir(parents=True, exist_ok=True)

    # 1. 读取股票池
    with MonitorDB() as db:
        pool_stocks = _get_pool_stocks_with_names(db)
    if not pool_stocks:
        print("[警告] 股票池为空，跳过监控")
        return {"status": "empty", "scored_count": 0, "triggered_count": 0}

    print(f"股票池: {len(pool_stocks)} 只")

    # 2. 写临时股票列表
    temp_list = temp_dir / "_pool_list.txt"
    temp_list.write_text(
        "\n".join(f"{code} {name}" for code, name in pool_stocks),
        encoding="utf-8",
    )

    # 3. 下载K线数据
    print("=" * 50)
    print("[1/3] 获取K线数据...")
    print("=" * 50)
    try:
        fetch_kline(
            stocklist_override=str(temp_list),
            out_dir_override=str(temp_dir),
        )
    except Exception as e:
        logger.error("K线数据获取失败: %s", e)
        with MonitorDB() as db:
            db.create_monitor_run(
                pool_size=len(pool_stocks),
                config=config,
                summary={},
                status="failed",
                error_msg=str(e),
            )
        return {"status": "failed", "error": str(e)}

    # 4. 评分
    print("\n" + "=" * 50)
    print("[2/3] 评分分析...")
    print("=" * 50)
    result = run_rating(temp_dir)
    if result is None:
        print("[错误] 评分失败")
        return {"status": "failed"}

    results = result["results"]
    print(f"评分完成: {len(results)} 只股票")

    # 5. 检查阈值
    triggered = _check_thresholds(results, config)

    # 6. 保存到数据库
    print("\n" + "=" * 50)
    print("[3/3] 保存结果 & 通知...")
    print("=" * 50)
    summary = {
        "scored_count": len(results),
        "triggered_count": len(triggered),
    }
    with MonitorDB() as db:
        run_id = db.create_monitor_run(
            pool_size=len(pool_stocks),
            config=config,
            summary=summary,
        )
        # 注入股票名称（从股票池获取）
        code_name_map = {code: name for code, name in pool_stocks}
        result_dicts = []
        for r in results:
            d = asdict(r)
            d["name"] = code_name_map.get(d["code"], "")
            result_dicts.append(d)
        db.save_monitor_results(run_id, result_dicts)
        # 保存K线数据（在清理临时文件前）
        kline_count = db.save_kline_batch(run_id, temp_dir)
        if kline_count:
            print(f"  K线数据: {kline_count} 条")
        print(f"  运行记录: run_id={run_id}")
        print(f"  评分结果: {len(results)} 只")

    # 7. 发送通知
    if triggered:
        _send_notifications(config, run_id, triggered, len(results))

    # 8. 清理临时文件
    with MonitorDB() as db:
        deleted = db.cleanup_dir(temp_dir)
        if deleted:
            print(f"  已清理 {deleted} 个临时文件")

    print(f"\n监控完成！触发 {len(triggered)}/{len(results)} 只")
    return {
        "status": "success",
        "run_id": run_id,
        **summary,
    }


def _check_thresholds(results, config: dict) -> list[dict]:
    """按配置阈值过滤触发通知的结果。"""
    thresholds = config.get("thresholds", {})
    notify_signals = thresholds.get("notify_on_signal", ["B1", "B2"])
    min_total = thresholds.get("min_total", 70)
    verdicts = thresholds.get("verdicts", ["PASS", "WATCH"])

    triggered = []
    for r in results:
        d = asdict(r)
        if (d["signal_type"] in notify_signals
                and d["total"] >= min_total
                and d["verdict"] in verdicts):
            triggered.append(d)
    return triggered


def _send_notifications(config: dict, run_id: int,
                        triggered: list[dict], total_count: int) -> None:
    """格式化并发送通知。"""
    notifier = NotifierFactory.create(config)
    if not notifier.enabled_channels:
        print("  [跳过] 无启用的通知渠道")
        # 仍然标记触发
        with MonitorDB() as db:
            db.mark_triggered(run_id, [t["code"] for t in triggered])
            db.update_monitor_run(run_id, triggered_count=len(triggered))
        return

    title, content = _format_notification(triggered, total_count)
    results = notifier.send_all(title, content)

    # 记录通知日志
    with MonitorDB() as db:
        db.mark_triggered(run_id, [t["code"] for t in triggered])
        db.update_monitor_run(run_id, triggered_count=len(triggered))
        for ch_name, success in results.items():
            db.save_notify_log(
                run_id=run_id,
                channel="unknown",
                channel_name=ch_name,
                title=title,
                content_summary=content[:200],
                success=success,
            )

    success_count = sum(1 for v in results.values() if v)
    print(f"  通知发送: {success_count}/{len(results)} 渠道成功")


def _format_notification(triggered: list[dict], total_count: int) -> tuple[str, str]:
    """格式化通知标题和内容（Markdown格式）。"""
    from datetime import datetime
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    title = f"股票池监控报告 ({now})"

    # 按信号类型分组
    b1_stocks = [t for t in triggered if t["signal_type"] == "B1"]
    b2_stocks = [t for t in triggered if t["signal_type"] == "B2"]
    other_stocks = [t for t in triggered if t["signal_type"] not in ("B1", "B2")]

    lines = [
        f"> 触发 **{len(triggered)}** 只 | 总池 **{total_count}** 只",
        "",
    ]

    def _table(stocks: list[dict], header: str) -> None:
        if not stocks:
            return
        lines.append(f"### {header}")
        lines.append("| 代码 | 收盘 | 涨幅% | 总分 | 评级 | 信号 | 盈亏比 |")
        lines.append("|------|------|-------|------|------|------|--------|")
        for s in stocks:
            change = f"+{s['change_pct']:.1f}" if s['change_pct'] > 0 else f"{s['change_pct']:.1f}"
            lines.append(
                f"| {s['code']} | {s['close']:.2f} | {change} | "
                f"{s['total']:.1f} | {s['grade']} | {s['signal_name']} | "
                f"{s['rr_ratio']:.1f}:1 |"
            )
        lines.append("")

    _table(b1_stocks, "B1 信号")
    _table(b2_stocks, "B2 信号")
    _table(other_stocks, "其他信号")

    return title, "\n".join(lines)


def cmd_run(args) -> None:
    """执行一次监控循环。"""
    config = _load_config(getattr(args, "config", None))
    result = run_daily_cycle(config)
    if result.get("status") == "failed":
        sys.exit(1)


def cmd_schedule(args) -> None:
    """启动定时调度器。"""
    from pipeline.scheduler import MonitorScheduler

    config = _load_config(getattr(args, "config", None))
    print("启动监控调度器...")

    scheduler = MonitorScheduler(config, run_daily_cycle)
    scheduler.start_blocking()


# ── 历史查询 ──────────────────────────────────────────

def cmd_history(args) -> None:
    """查看监控历史。"""
    with MonitorDB() as db:
        action = getattr(args, "hist_action", None)
        if action == "stock":
            _show_stock_history(db, args.stock_code)
        elif action == "run":
            _show_run_detail(db, args.run_id, args)
        else:
            _show_run_list(db)


def _show_run_list(db: MonitorDB) -> None:
    """列出所有监控运行。"""
    runs = db.list_monitor_runs()
    if not runs:
        print("暂无监控记录")
        return
    print(f"最近 {len(runs)} 次监控运行：")
    print("-" * 70)
    for r in runs:
        status_mark = "✓" if r["status"] == "success" else "✗"
        print(
            f"  #{r['id']}  {r['run_date']} {r['run_time']}  "
            f"池:{r['pool_size']} 评:{r['scored_count']} "
            f"触发:{r['triggered_count']}  {status_mark}"
        )


def _show_run_detail(db: MonitorDB, run_id: int, args) -> None:
    """显示某次运行详情。"""
    run = db.get_monitor_run(run_id)
    if not run:
        print(f"未找到运行记录: #{run_id}")
        return

    print(f"运行 #{run_id}  {run['run_date']} {run['run_time']}")
    print(f"  池: {run['pool_size']}  评分: {run['scored_count']}  "
          f"触发: {run['triggered_count']}  状态: {run['status']}")
    print()

    results = db.get_monitor_results(run_id)
    if not results:
        print("  无评分结果")
        return

    # 应用筛选
    signal = getattr(args, "signal", None)
    verdict = getattr(args, "verdict", None)
    if signal:
        results = [r for r in results if r["signal_type"] == signal]
    if verdict:
        results = [r for r in results if r["verdict"] == verdict]

    print(f"{'代码':<8} {'收盘':>7} {'涨幅%':>7} {'总分':>6} "
          f"{'评级':>4} {'判定':<6} {'信号':<10} {'盈亏比':>6}")
    print("-" * 70)
    for r in results:
        change = f"+{r['change_pct']:.1f}" if r['change_pct'] > 0 else f"{r['change_pct']:.1f}"
        triggered = "★" if r["is_triggered"] else " "
        print(
            f"{triggered}{r['code']:<7} {r['close_price']:>7.2f} {change:>7} "
            f"{r['total']:>6.1f} {r['grade']:>4} {r['verdict']:<6} "
            f"{r['signal_name']:<10} {r['rr_ratio']:>5.1f}:1"
        )


def _show_stock_history(db: MonitorDB, code: str) -> None:
    """显示某股票的历史监控数据。"""
    history = db.get_stock_history(code, days=60)
    if not history:
        print(f"未找到 {code} 的监控记录")
        return

    print(f"{code} 最近 {len(history)} 次监控结果：")
    print("-" * 70)
    for h in history:
        change = f"+{h['change_pct']:.1f}" if h['change_pct'] > 0 else f"{h['change_pct']:.1f}"
        triggered = "★" if h["is_triggered"] else " "
        print(
            f"  {triggered} {h['run_date']} {h['run_time']}  "
            f"收盘:{h['close_price']:.2f} {change:>6}%  "
            f"总分:{h['total']:.1f} {h['grade']} {h['verdict']} "
            f"{h['signal_name']}"
        )


# ── CLI 入口 ──────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="股票池长期监控",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python -m pipeline.monitor pool list
  python -m pipeline.monitor pool add 000423 "东阿阿胶"
  python -m pipeline.monitor pool import ./my_stocks.txt
  python -m pipeline.monitor run
  python -m pipeline.monitor schedule
  python -m pipeline.monitor history
  python -m pipeline.monitor history 1 --signal B1
  python -m pipeline.monitor history stock 000423
        """,
    )
    subparsers = parser.add_subparsers(dest="command")

    # pool 子命令
    pool_parser = subparsers.add_parser("pool", help="股票池管理")
    pool_sub = pool_parser.add_subparsers(dest="pool_action")

    pool_add = pool_sub.add_parser("add", help="添加股票")
    pool_add.add_argument("code", help="股票代码")
    pool_add.add_argument("name", nargs="?", default="", help="股票名称")
    pool_add.add_argument("--tags", default="", help="标签（逗号分隔）")
    pool_add.set_defaults(func=cmd_pool_add)

    pool_remove = pool_sub.add_parser("remove", help="移除股票")
    pool_remove.add_argument("code", help="股票代码")
    pool_remove.set_defaults(func=cmd_pool_remove)

    pool_list = pool_sub.add_parser("list", help="列出股票")
    pool_list.add_argument("--tag", help="按标签筛选")
    pool_list.set_defaults(func=cmd_pool_list)

    pool_import = pool_sub.add_parser("import", help="从文件导入")
    pool_import.add_argument("file", help="股票列表文件路径")
    pool_import.set_defaults(func=cmd_pool_import)

    # run 子命令
    run_parser = subparsers.add_parser("run", help="执行一次监控")
    run_parser.add_argument("--config", type=Path, help="配置文件路径")
    run_parser.set_defaults(func=cmd_run)

    # schedule 子命令
    sched_parser = subparsers.add_parser("schedule", help="启动定时调度")
    sched_parser.add_argument("--config", type=Path, help="配置文件路径")
    sched_parser.set_defaults(func=cmd_schedule)

    # history 子命令
    hist_parser = subparsers.add_parser("history", help="查看监控历史")
    hist_sub = hist_parser.add_subparsers(dest="hist_action")

    hist_default = hist_sub.add_parser("runs", help="列出所有监控运行")
    hist_default.set_defaults(func=cmd_history, hist_action="runs")

    hist_run = hist_sub.add_parser("run", help="查看某次运行详情")
    hist_run.add_argument("run_id", type=int, help="运行ID")
    hist_run.add_argument("--signal", help="按信号类型筛选 (B1/B2)")
    hist_run.add_argument("--verdict", help="按判定筛选 (PASS/WATCH/FAIL)")
    hist_run.set_defaults(func=cmd_history, hist_action="run")

    hist_stock = hist_sub.add_parser("stock", help="查看股票历史")
    hist_stock.add_argument("stock_code", help="股票代码")
    hist_stock.set_defaults(func=cmd_history, hist_action="stock")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.parse_args([args.command, "--help"])


if __name__ == "__main__":
    main()
