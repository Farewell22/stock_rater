# -*- coding: utf-8 -*-
"""
监控池 — 监控池管理、监控数据库、长期监控设置
"""
import json
import sys
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Stock_rater 股票评分系统",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from web.utils.auth import require_auth
require_auth()

from web.utils.monitor_service import (
    get_pool_stocks, add_pool_stock, remove_pool_stock,
    import_pool_stocks_batch, parse_stock_input, trigger_monitor_run,
)
from web.utils.db_helper import (
    list_monitor_runs, get_monitor_run, query_monitor_results,
    get_monitor_results, get_stock_history, delete_monitor_run,
    query_monitor_results_with_annotations, get_monitor_annotation_stats,
)
from web.utils.ui_components import (
    build_annotated_dataframe, render_annotation_editor,
    render_annotation_detail_editor, render_kline_export_buttons,
    render_review_buttons,
)
from web.utils.config_manager import (
    load_config, save_config, save_as_default, restore_default,
    has_default, list_backups, restore_from_backup,
)

st.title("📡 监控池")

tab_pool, tab_db, tab_settings = st.tabs(["📋 监控池管理", "🗄️ 监控数据库", "⚙️ 设置"])


# ══════════════════════════════════════════════════════
# Tab 1: 监控池管理 (来源: 3_📡_监控池管理.py)
# ══════════════════════════════════════════════════════
with tab_pool:
    st.subheader("监控池管理")
    st.caption("管理长期监控的股票池")

    # ── 添加单只股票 ──
    st.subheader("添加股票")
    with st.form("add_stock_form"):
        ac1, ac2, ac3, ac4 = st.columns(4)
        with ac1:
            new_code = st.text_input("股票代码 *", placeholder="000423")
        with ac2:
            new_name = st.text_input("股票名称", placeholder="东阿阿胶")
        with ac3:
            new_tags = st.text_input("标签", placeholder="可选")
        with ac4:
            new_notes = st.text_input("备注", placeholder="可选")
        submitted = st.form_submit_button("➕ 添加", use_container_width=True)
        if submitted and new_code:
            try:
                add_pool_stock(new_code, name=new_name, tags=new_tags, notes=new_notes)
                st.success(f"已添加 {new_code}")
                st.rerun()
            except Exception as e:
                if "UNIQUE" in str(e):
                    st.warning(f"{new_code} 已在池中")
                else:
                    st.error(f"添加失败: {e}")

    st.divider()

    # ── 当前池 ──
    st.subheader("当前监控池")
    stocks = get_pool_stocks()
    if stocks:
        df = pd.DataFrame(stocks)

        # 删除功能
        for i, row in df.iterrows():
            col1, col2, col3, col4, col5 = st.columns([2, 2, 1, 2, 1])
            with col1:
                st.text(row["code"])
            with col2:
                st.text(row.get("name", ""))
            with col3:
                st.text(row.get("tags", ""))
            with col4:
                st.caption(f"添加于 {row.get('added_at', '')}")
            with col5:
                if st.button("删除", key=f"del_{row['code']}"):
                    remove_pool_stock(row["code"])
                    st.success(f"已删除 {row['code']}")
                    st.rerun()

        st.caption(f"共 {len(stocks)} 只股票")
    else:
        st.info("监控池为空")

    st.divider()

    # ── 批量导入 ──
    with st.expander("📋 批量导入"):
        import_text = st.text_area(
            "输入股票（每行一个，支持 '000423 东阿阿胶' 或纯 '000423'）",
            height=150,
            placeholder="000423 东阿阿胶\n000429\n600519 贵州茅台",
        )
        if st.button("📥 导入"):
            parsed = parse_stock_input(import_text)
            if parsed:
                count = import_pool_stocks_batch(parsed)
                st.success(f"成功导入 {count} 只股票")
                st.rerun()
            else:
                st.warning("未识别到有效股票代码")

    # ── 手动触发监控 ──
    st.divider()
    st.subheader("手动执行")
    if st.button("🚀 立即执行监控", use_container_width=True, type="primary"):
        with st.spinner("正在执行监控，请稍候..."):
            try:
                result = trigger_monitor_run()
                st.success("监控执行完成！")
                c1, c2, c3 = st.columns(3)
                with c1:
                    st.metric("评分数", result.get("scored_count", "?"))
                with c2:
                    st.metric("触发通知", result.get("triggered_count", "?"))
                with c3:
                    st.metric("状态", result.get("status", "?"))
            except Exception as e:
                st.error(f"执行失败: {e}")


# ══════════════════════════════════════════════════════
# Tab 2: 监控数据库 (来源: 5_🗄️_监控数据库.py)
# ══════════════════════════════════════════════════════
with tab_db:
    st.subheader("监控数据库")
    st.caption("查看长期监控运行记录")

    view_mode = st.radio("查看方式", ["按运行查看", "按股票查看"], horizontal=True)

    if view_mode == "按运行查看":
        # ── 运行列表 ──
        runs = list_monitor_runs(limit=100)
        if not runs:
            st.info("暂无监控运行记录")
        else:
            run_options = {f"#{r['id']} — {r.get('run_date', '')} ({r.get('scored_count', 0)}只, 触发{r.get('triggered_count', 0)}只)": r["id"]
                           for r in runs}
            selected_label = st.selectbox("选择监控运行", list(run_options.keys()))
            run_id = run_options[selected_label]

            run_info = get_monitor_run(run_id)
            if run_info:
                c1, c2, c3, c4 = st.columns(4)
                with c1:
                    st.metric("运行ID", run_info["id"])
                with c2:
                    st.metric("日期", f"{run_info.get('run_date', '')} {run_info.get('run_time', '')}")
                with c3:
                    st.metric("评分数", run_info.get("scored_count", 0))
                with c4:
                    st.metric("触发通知", run_info.get("triggered_count", 0))

                # 标注统计摘要
                try:
                    stats = get_monitor_annotation_stats(run_id)
                    sc1, sc2, sc3 = st.columns(3)
                    sc1.metric("✅ 成功", stats.get("success", 0))
                    sc2.metric("❌ 失败", stats.get("fail", 0))
                    sc3.metric("未标记", stats.get("unmarked", 0))
                except Exception:
                    pass

                # 操作按钮
                st.divider()
                if st.button("🗑️ 删除运行", use_container_width=True, type="secondary"):
                    delete_monitor_run(run_id)
                    st.success("已删除")
                    st.rerun()

                # 一键复盘
                st.divider()
                st.subheader("一键复盘")
                render_review_buttons(run_id, run_info["run_date"], "monitor")

                # 筛选
                st.divider()
                f1, f2, f3, f4 = st.columns(4)
                with f1:
                    verdict_filter = st.multiselect("判定", ["PASS", "WATCH", "FAIL"], default=[])
                with f2:
                    signal_filter = st.multiselect("信号", ["B1", "B2", "无信号", "其他"], default=[])
                with f3:
                    min_total = st.slider("最低总分", 0, 100, 0)
                with f4:
                    annotation_filter = st.selectbox("标记", ["全部", "✅成功", "❌失败", "未标记"])

                kwargs = {}
                if verdict_filter:
                    kwargs["verdict"] = verdict_filter
                if signal_filter:
                    kwargs["signal_type"] = signal_filter
                if min_total > 0:
                    kwargs["min_total"] = min_total
                if annotation_filter != "全部":
                    kwargs["annotation_status"] = (
                        "success" if annotation_filter == "✅成功"
                        else "fail" if annotation_filter == "❌失败"
                        else "unmarked"
                    )

                results = query_monitor_results_with_annotations(run_id, **kwargs)

                if results:
                    col_map = {
                        "code": "代码", "name": "名称",
                        "close_price": "收盘价", "change_pct": "涨跌幅(%)",
                        "total": "总分", "grade": "等级",
                        "verdict": "判定", "signal_type": "信号",
                        "is_triggered": "已触发", "rr_ratio": "盈亏比",
                        "stop_price": "止损", "stop_tight": "紧止损",
                        "return_3d": "三日收益率(%)", "return_7d": "七日收益率(%)",
                    }

                    df_display = build_annotated_dataframe(results, col_map)

                    # 标注编辑表格
                    render_annotation_editor(
                        df_display, run_id, "monitor", "monitor", results
                    )

                    # 导出
                    st.divider()
                    ec1, ec2 = st.columns(2)
                    with ec1:
                        csv_buf = BytesIO()
                        df_export = pd.DataFrame(results)
                        export_cols = [c for c in col_map if c in df_export.columns]
                        df_export = df_export[export_cols].rename(columns=col_map)
                        # 添加标注列
                        _ANNOTATION_MAP = {1: "✅成功", 0: "❌失败"}
                        df_export.insert(0, "标记", pd.Series(results).apply(
                            lambda r: _ANNOTATION_MAP.get(int(r["is_successful"]), "未标记")
                            if r.get("is_successful") is not None and not pd.isna(r.get("is_successful"))
                            else "未标记"
                        ))
                        df_export["备注"] = [r.get("ann_notes", "") or "" for r in results]
                        df_export["标签"] = [r.get("ann_tags", "") or "" for r in results]
                        df_export["实际收益率(%)"] = [r.get("actual_return", None) for r in results]
                        df_export.to_csv(csv_buf, index=False, encoding="utf-8-sig")
                        st.download_button("📥 下载 CSV", csv_buf.getvalue(),
                                           file_name=f"monitor_{run_id}_results.csv", mime="text/csv")
                    with ec2:
                        json_buf = BytesIO()
                        export_results = []
                        _ANNOTATION_MAP = {1: "✅成功", 0: "❌失败"}
                        for r in results:
                            er = {col_map.get(k, k): v for k, v in r.items() if k in col_map}
                            ann_val = r.get("is_successful")
                            er["标记"] = _ANNOTATION_MAP.get(int(ann_val), "未标记") if ann_val is not None and not pd.isna(ann_val) else "未标记"
                            er["备注"] = r.get("ann_notes", "") or ""
                            er["标签"] = r.get("ann_tags", "") or ""
                            er["实际收益率(%)"] = r.get("actual_return", None)
                            export_results.append(er)
                        json_buf.write(json.dumps(export_results, ensure_ascii=False, indent=2).encode("utf-8"))
                        st.download_button("📥 下载 JSON", json_buf.getvalue(),
                                           file_name=f"monitor_{run_id}_results.json", mime="application/json")

                    # K线ZIP导出
                    st.divider()
                    st.subheader("K线数据导出")
                    render_kline_export_buttons(run_id, "monitor")

                    # 标注详情编辑
                    st.divider()
                    st.subheader("标注详情")
                    render_annotation_detail_editor(run_id, "monitor", results, "monitor")

                else:
                    st.info("无匹配结果")

    else:
        # ── 按股票查看 ──
        st.subheader("按股票查看历史趋势")
        stock_code = st.text_input("输入股票代码（如 000423）")

        if stock_code:
            days = st.slider("查看天数", 7, 180, 60)
            history = get_stock_history(stock_code, days=days)

            if history:
                df_h = pd.DataFrame(history)
                df_h["run_date"] = pd.to_datetime(df_h["run_date"])

                # 趋势图
                chart_data = df_h[["run_date", "total"]].set_index("run_date")
                st.subheader(f"{stock_code} — 总分趋势")
                st.line_chart(chart_data)

                # 详细数据
                st.dataframe(df_h, use_container_width=True, hide_index=True)
            else:
                st.info(f"未找到 {stock_code} 的监控记录")


# ══════════════════════════════════════════════════════
# Tab 3: 设置 (来源: 1_⚙️_配置管理.py Tab3 长期监控)
# ══════════════════════════════════════════════════════
with tab_settings:
    st.subheader("长期监控配置 (stock_monitor.yaml)")

    # ── 通用保存/恢复按钮 ──────────────────────────────
    def _render_action_buttons(name: str):
        """渲染保存、保存默认、恢复默认按钮"""
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            if st.button("💾 保存配置", key=f"save_{name}", use_container_width=True):
                st.session_state[f"_save_{name}"] = True
        with col2:
            if st.button("📌 保存为默认", key=f"default_{name}", use_container_width=True):
                try:
                    p = save_as_default(name)
                    st.success(f"已保存为默认配置")
                except Exception as e:
                    st.error(f"保存失败: {e}")
        with col3:
            disabled = not has_default(name)
            if st.button("🔄 恢复默认", key=f"restore_{name}", disabled=disabled, use_container_width=True):
                try:
                    restore_default(name)
                    st.success("已恢复默认配置，请刷新页面查看")
                    st.rerun()
                except FileNotFoundError as e:
                    st.error(str(e))
        with col4:
            backups = list_backups(name)
            if backups:
                backup_names = [b["name"] for b in backups[:10]]
                selected = st.selectbox("历史备份", backup_names, key=f"bk_{name}", label_visibility="collapsed")
                if st.button("恢复备份", key=f"bk_restore_{name}"):
                    try:
                        bp = next(b["path"] for b in backups if b["name"] == selected)
                        restore_from_backup(name, bp)
                        st.success("已恢复备份")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))

    cfg = load_config("stock_monitor")

    if cfg:
        # 调度
        st.markdown("#### 监控调度")
        sched = cfg.get("schedule", {})
        sch1, sch2, sch3, sch4 = st.columns(4)
        with sch1:
            sched_enabled = st.checkbox("启用调度", value=bool(sched.get("enabled", True)))
        with sch2:
            sched_hour = st.number_input("时", value=int(sched.get("hour", 14)), min_value=0, max_value=23)
        with sch3:
            sched_min = st.number_input("分", value=int(sched.get("minute", 30)), min_value=0, max_value=59)
        with sch4:
            sched_dow = st.text_input("星期", value=str(sched.get("day_of_week", "mon-fri")))

        # 调度器状态显示
        from web.utils.scheduler_service import get_job_status
        job_status = get_job_status("monitor")
        if job_status:
            next_run = job_status.get("next_run", "未调度")
            if sched_enabled:
                st.info(f"调度器状态：已注册 | 下次执行: {next_run}")
            else:
                st.warning("调度器状态：已禁用")

        # 获取配置
        st.markdown("#### K线获取配置")
        from web.utils.config_manager import load_config as _load_fk
        _fk_cfg = _load_fk("fetch_kline")
        st.info(f"全局数据源: **{_fk_cfg.get('data_source', 'tencent')}** （在配置管理页面修改）")
        fetch = cfg.get("fetch", {})
        fk1, fk2 = st.columns(2)
        with fk1:
            fetch_start = st.text_input("开始日期", value=str(fetch.get("start", "20251001")), key="mon_start")
        with fk2:
            fetch_workers = st.number_input("并发线程", value=int(fetch.get("workers", 8)), min_value=1, max_value=32)

        # 阈值
        st.markdown("#### 通知触发阈值")
        thresh = cfg.get("thresholds", {})
        th1, th2, th3 = st.columns(3)
        with th1:
            notify_signals = st.multiselect("触发信号", ["B1", "B2"],
                                            default=thresh.get("notify_on_signal", ["B1", "B2"]))
        with th2:
            min_total = st.number_input("最低总分", value=int(thresh.get("min_total", 70)),
                                        min_value=0, max_value=100)
        with th3:
            notify_verdicts = st.multiselect("判定类型", ["PASS", "WATCH"],
                                             default=thresh.get("verdicts", ["PASS", "WATCH"]))

        # 数据库
        st.markdown("#### 数据库与存储")
        db_cfg = cfg.get("database", {})
        st1, st2 = st.columns(2)
        with st1:
            db_path = st.text_input("数据库路径", value=str(db_cfg.get("path", "./data/stock_monitor.db")))
        with st2:
            temp_dir = st.text_input("临时数据目录", value=str(cfg.get("temp_dir", "./data/monitor_raw")))

        # 通知渠道
        st.markdown("#### 通知渠道")
        channels = cfg.get("notify", {}).get("channels", [])
        edited_channels = []
        for i, ch in enumerate(channels):
            ch_type = ch.get("type", "")
            with st.expander(f"渠道 {i+1}: {ch.get('name', ch_type)} ({ch_type})", expanded=False):
                nc1, nc2 = st.columns(2)
                with nc1:
                    ch_name = st.text_input("名称", value=str(ch.get("name", "")), key=f"ch_name_{i}")
                    ch_enabled = st.checkbox("启用", value=bool(ch.get("enabled", True)), key=f"ch_en_{i}")
                with nc2:
                    if ch_type == "email":
                        ch_email = st.text_input("邮箱", value=str(ch.get("email", "")), key=f"ch_email_{i}")
                        ch_password = st.text_input("密码", value=str(ch.get("password", "")),
                                                    type="password", key=f"ch_pwd_{i}")
                        ch_to = st.text_input("收件人(逗号分隔)",
                                              value=",".join(ch.get("to_emails", [])), key=f"ch_to_{i}")
                        edited_channels.append({
                            "type": "email", "name": ch_name, "email": ch_email,
                            "password": ch_password,
                            "to_emails": [e.strip() for e in ch_to.split(",") if e.strip()],
                            "enabled": ch_enabled,
                            "use_ssl": ch.get("use_ssl", True),
                            "max_retries": ch.get("max_retries", 3),
                            "timeout": ch.get("timeout", 10),
                        })
                    else:
                        webhook = st.text_input("Webhook URL", value=str(ch.get("webhook_url", "")),
                                                type="password", key=f"ch_webhook_{i}")
                        edited_channels.append({
                            "type": ch_type, "name": ch_name,
                            "webhook_url": webhook, "enabled": ch_enabled,
                        })

        # 日志
        st.markdown("#### 日志")
        log_cfg = cfg.get("logging", {})
        lc1, lc2 = st.columns(2)
        with lc1:
            log_level = st.selectbox("日志级别", ["DEBUG", "INFO", "WARNING", "ERROR"],
                                     index=["DEBUG", "INFO", "WARNING", "ERROR"].index(log_cfg.get("level", "INFO")))
        with lc2:
            log_file = st.text_input("日志文件", value=str(log_cfg.get("file", "./data/logs/stock_monitor.log")))

        # 保存逻辑
        if st.session_state.pop(f"_save_stock_monitor", False):
            new_cfg = {
                "schedule": {"enabled": sched_enabled, "hour": sched_hour,
                             "minute": sched_min, "day_of_week": sched_dow},
                "fetch": {"start": fetch_start,
                          "end": fetch.get("end", "today"), "workers": fetch_workers},
                "thresholds": {"notify_on_signal": notify_signals, "min_total": min_total,
                               "verdicts": notify_verdicts},
                "database": {"path": db_path},
                "temp_dir": temp_dir,
                "notify": {"channels": edited_channels},
                "logging": {"level": log_level, "file": log_file},
            }
            try:
                save_config("stock_monitor", new_cfg)
                from web.utils.scheduler_service import reload_scheduler
                reload_scheduler()
                st.success("配置已保存，调度器已重新加载！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("stock_monitor")
    else:
        st.warning("未找到配置文件")
