# -*- coding: utf-8 -*-
"""
数据库查询与标注工具

用法:
  python -m pipeline.db_query                         # 列出所有运行记录
  python -m pipeline.db_query 1                       # 查看第1次运行评分结果
  python -m pipeline.db_query 1 --signal B1           # 筛选B1信号
  python -m pipeline.db_query 1 --verdict PASS        # 筛选PASS
  python -m pipeline.db_query 1 --min-total 60        # 筛选总分>=60
  python -m pipeline.db_query annotate 1 301587 --success   # 标记成功
  python -m pipeline.db_query annotate 1 301587 --return 15 --notes "涨了15%"
  python -m pipeline.db_query rename 1 "新名称"
  python -m pipeline.db_query delete 1
  python -m pipeline.db_query successful              # 查看所有成功选股
  python -m pipeline.db_query export 1                # 导出第1次运行为CSV
  python -m pipeline.db_query export 1 --format json  # 导出为JSON
  python -m pipeline.db_query export successful       # 导出所有成功选股
  python -m pipeline.db_query export db               # 导出整个数据库副本
  python -m pipeline.db_query export 1                # 导出第1次运行为CSV
  python -m pipeline.db_query export 1 --format json  # 导出为JSON
  python -m pipeline.db_query export successful       # 导出所有成功选股
  python -m pipeline.db_query export db               # 导出整个数据库副本
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.db import StockRaterDB


def _fmt_verdict(v: str) -> str:
    """对齐 verdict 显示。"""
    if v == "PASS":
        return "✓ PASS   "
    elif v == "WATCH":
        return "○ WATCH  "
    else:
        return f"✗ {v:<8s}"


def cmd_list(args: argparse.Namespace) -> None:
    """列出所有运行记录。"""
    with StockRaterDB() as db:
        runs = db.list_runs(limit=args.limit)
    if not runs:
        print("暂无运行记录")
        return

    print(f"{'ID':>4}  {'日期':>12}  {'名称':<20}  {'股票数':>6}  {'统计摘要'}")
    print("-" * 90)
    for r in runs:
        name = r["name"] or "(未命名)"
        summary = r.get("summary_json") or r.get("summary", {})
        if isinstance(summary, str):
            import json
            summary = json.loads(summary)
        summary_str = (f"P={summary.get('pass',0)} W={summary.get('watch',0)} "
                       f"F={summary.get('fail',0)} | B1={summary.get('b1',0)} B2={summary.get('b2',0)}")
        print(f"{r['id']:>4}  {r['run_date']:>12}  {name:<20}  {r['stock_count']:>6}  {summary_str}")


def cmd_show(args: argparse.Namespace) -> None:
    """查看某次运行的评分结果。"""
    run_id = args.run_id
    with StockRaterDB() as db:
        run = db.get_run(run_id)
        if run is None:
            print(f"运行记录不存在: run_id={run_id}")
            return
        results = db.query_results(
            run_id,
            verdict=args.verdict,
            signal_type=args.signal,
            min_total=args.min_total,
        )

    name = run["name"] or "(未命名)"
    print(f"\n运行 #{run_id} | {run['run_date']} {run['run_time']} | {name}")
    print(f"共 {len(results)} 条结果（筛选条件: "
          f"verdict={args.verdict or '全部'}, signal={args.signal or '全部'}, "
          f"min_total={args.min_total or '无'}）")
    print()

    if not results:
        print("无匹配结果")
        return

    # 表头
    print(f"{'排名':>4} {'代码':>8} {'收盘':>8} {'涨幅%':>7} "
          f"{'总分':>6} {'评级':>4} {'判定':>18} {'波段':>8} {'战法':>4} {'信号':>8} {'盈亏比':>7}")
    print("-" * 105)

    for r in results:
        chg = f"+{r['change_pct']}" if r["change_pct"] > 0 else f"{r['change_pct']}"
        verdict_str = _fmt_verdict(r["verdict"])
        rr = r.get("rr_ratio", 1.0)
        print(f"{r['rank']:>4} {r['code']:>8} {r['close_price']:>8.2f} {chg:>7} "
              f"{r['total']:>6.1f} {r['grade']:>4} {verdict_str:>18} "
              f"{r['trend_class']:>8} {r['signal_type']:>4} {r['signal_name']:>8} {rr}:1")


def cmd_annotate(args: argparse.Namespace) -> None:
    """标注某只股票。"""
    run_id = args.run_id
    code = args.code

    with StockRaterDB() as db:
        # 检查运行记录是否存在
        run = db.get_run(run_id)
        if run is None:
            print(f"运行记录不存在: run_id={run_id}")
            return
        ok = db.annotate_stock(
            run_id, code,
            is_successful=args.success,
            notes=args.notes,
            actual_return=args.return_pct,
            tags=args.tags,
        )
    if ok:
        label = "成功" if args.success else "已标注"
        print(f"已标记 run_id={run_id} {code} → {label}")
        if args.notes:
            print(f"  备注: {args.notes}")
        if args.return_pct is not None:
            print(f"  实际收益: {args.return_pct}%")
    else:
        print("标注失败")


def cmd_rename(args: argparse.Namespace) -> None:
    """重命名运行记录。"""
    with StockRaterDB() as db:
        ok = db.update_run_name(args.run_id, args.new_name)
    if ok:
        print(f"已重命名 run_id={args.run_id} → \"{args.new_name}\"")
    else:
        print(f"重命名失败: run_id={args.run_id} 不存在")


def cmd_delete(args: argparse.Namespace) -> None:
    """删除运行记录。"""
    with StockRaterDB() as db:
        run = db.get_run(args.run_id)
        if run is None:
            print(f"运行记录不存在: run_id={args.run_id}")
            return
        name = run["name"] or "(未命名)"
        ok = db.delete_run(args.run_id)
    if ok:
        print(f"已删除 run_id={args.run_id} ({name})")
    else:
        print("删除失败")


def cmd_successful(args: argparse.Namespace) -> None:
    """查看所有成功选股。"""
    with StockRaterDB() as db:
        picks = db.get_successful_picks(limit=args.limit)
    if not picks:
        print("暂无成功选股记录")
        return

    print(f"\n共 {len(picks)} 只成功选股")
    print()
    print(f"{'运行日期':>12} {'运行名称':<16} {'代码':>8} {'收盘':>8} {'评级':>4} {'信号':>8} {'实际收益':>8} {'备注'}")
    print("-" * 100)
    for p in picks:
        run_name = p.get("run_name", "") or "(未命名)"
        ret = f"{p['actual_return']}%" if p.get("actual_return") is not None else "-"
        notes = p.get("notes", "") or ""
        print(f"{p['run_date']:>12} {run_name:<16} {p['code']:>8} {p['close_price']:>8.2f} "
              f"{p['grade']:>4} {p['signal_name']:>8} {ret:>8} {notes}")


def _default_export_dir() -> Path:
    """导出目录: 项目根目录/data/exports/"""
    d = Path(__file__).resolve().parent.parent / "data" / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cmd_export(args: argparse.Namespace) -> None:
    """导出记录为 CSV/JSON 文件，或导出整个数据库副本。"""
    target = args.target
    fmt = args.format  # csv / json
    out_dir = Path(args.output) if args.output else _default_export_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    with StockRaterDB() as db:
        # --- 导出整个数据库副本 ---
        if target == "db":
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            dst = out_dir / f"stock_rater_{ts}.db"
            shutil.copy2(db.db_path, dst)
            print(f"数据库副本已导出: {dst}")
            return

        # --- 导出成功选股 ---
        if target == "successful":
            picks = db.get_successful_picks(limit=9999)
            if not picks:
                print("暂无成功选股记录")
                return
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"successful_picks_{ts}"
            _write_export(picks, [
                "run_date", "run_name", "code", "close_price", "grade",
                "verdict", "signal_type", "signal_name", "actual_return",
                "notes", "tags",
            ], out_dir, filename, fmt, "成功选股")
            return

        # --- 导出某次运行的评分结果 ---
        try:
            run_id = int(target)
        except ValueError:
            print(f"无效的导出目标: {target}  (支持: run_id数字 / successful / db)")
            return

        run = db.get_run(run_id)
        if run is None:
            print(f"运行记录不存在: run_id={run_id}")
            return

        results = db.query_results(
            run_id,
            verdict=args.verdict,
            signal_type=args.signal,
            min_total=args.min_total,
        )
        if not results:
            print("无匹配结果可导出")
            return

        name_slug = (run["name"] or "unnamed").replace(" ", "_")[:20]
        filename = f"run{run_id}_{name_slug}_{run['run_date']}"
        _write_export(results, [
            "rank", "code", "close_price", "change_pct", "vol_ratio",
            "position_pct", "score_trend", "score_position", "score_volume",
            "score_abnormal", "score_rr", "bonus", "total", "grade",
            "verdict", "signal_type", "signal_name", "trend_class",
            "stop_price", "target_price", "rr_ratio", "comment",
        ], out_dir, filename, fmt, f"运行 #{run_id}")


def _write_export(rows: list[dict], columns: list[str],
                  out_dir: Path, filename: str,
                  fmt: str, label: str) -> None:
    """将行数据写入 CSV 或 JSON 文件。"""
    if fmt == "json":
        path = out_dir / f"{filename}.json"
        data = [{k: row.get(k, "") for k in columns} for row in rows]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    else:
        path = out_dir / f"{filename}.csv"
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

    print(f"{label}已导出: {path} ({len(rows)} 条, {fmt.upper()})")


def main():
    # 预处理：如果第一个参数是纯数字，自动转换为 show 子命令
    # 例如: python -m pipeline.db_query 1 --signal B1 → show 1 --signal B1
    argv = sys.argv[1:]
    _SUBCOMMANDS = {"show", "annotate", "rename", "delete", "successful", "export"}
    if argv and argv[0] not in _SUBCOMMANDS and not argv[0].startswith("-"):
        try:
            int(argv[0])
            argv = ["show"] + argv
        except ValueError:
            pass

    parser = argparse.ArgumentParser(
        description="数据库查询与标注工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python -m pipeline.db_query                         # 列出所有运行
  python -m pipeline.db_query 1                       # 查看第1次运行结果
  python -m pipeline.db_query 1 --signal B1           # 筛选B1信号
  python -m pipeline.db_query annotate 1 301587 --success   # 标记成功
  python -m pipeline.db_query successful              # 查看成功选股
        """,
    )
    sub = parser.add_subparsers(dest="command")

    # --- show：查看评分结果 ---
    p_show = sub.add_parser("show", help="查看某次运行的评分结果")
    p_show.add_argument("run_id", type=int)
    p_show.add_argument("--signal", help="按信号类型筛选 (B1/B2/其他)")
    p_show.add_argument("--verdict", help="按判定筛选 (PASS/WATCH/FAIL)")
    p_show.add_argument("--min-total", type=float, help="最低总分")

    # --- annotate：标注股票 ---
    p_ann = sub.add_parser("annotate", help="标注股票")
    p_ann.add_argument("run_id", type=int)
    p_ann.add_argument("code", help="股票代码")
    p_ann.add_argument("--success", action="store_true", help="标记为成功选股")
    p_ann.add_argument("--notes", help="备注")
    p_ann.add_argument("--return", dest="return_pct", type=float, help="实际收益率%")
    p_ann.add_argument("--tags", help="标签（逗号分隔）")

    # --- rename：重命名 ---
    p_rename = sub.add_parser("rename", help="重命名运行记录")
    p_rename.add_argument("run_id", type=int)
    p_rename.add_argument("new_name", help="新名称")

    # --- delete：删除 ---
    p_del = sub.add_parser("delete", help="删除运行记录")
    p_del.add_argument("run_id", type=int)

    # --- successful：查看成功选股 ---
    p_succ = sub.add_parser("successful", help="查看所有成功选股")

    # --- export：导出记录 ---
    p_exp = sub.add_parser("export", help="导出记录为CSV/JSON")
    p_exp.add_argument("target", help="导出目标: run_id数字 / successful / db")
    p_exp.add_argument("--format", choices=["csv", "json"], default="csv",
                       help="导出格式 (默认csv)")
    p_exp.add_argument("-o", "--output", help="输出目录 (默认data/exports/)")
    p_exp.add_argument("--signal", help="按信号类型筛选 (B1/B2/其他)")
    p_exp.add_argument("--verdict", help="按判定筛选 (PASS/WATCH/FAIL)")
    p_exp.add_argument("--min-total", type=float, help="最低总分")

    # --- 全局参数 ---
    parser.add_argument("--limit", type=int, default=50, help="返回条数 (默认50)")

    args = parser.parse_args(argv)

    if args.command == "show":
        cmd_show(args)
    elif args.command == "annotate":
        cmd_annotate(args)
    elif args.command == "rename":
        cmd_rename(args)
    elif args.command == "delete":
        cmd_delete(args)
    elif args.command == "successful":
        cmd_successful(args)
    elif args.command == "export":
        cmd_export(args)
    else:
        # 无子命令 → 列出所有运行记录
        cmd_list(args)


if __name__ == "__main__":
    main()
