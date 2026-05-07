# -*- coding: utf-8 -*-
"""
周线定投 — 定投管理、定投数据库、周线定投设置
"""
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

from web.utils.weekly_invest_service import (
    get_wi_pool_stocks, add_wi_pool_stock, remove_wi_pool_stock,
    import_wi_pool_stocks_batch, get_latest_wi_results,
    trigger_weekly_invest_run,
)
from web.utils.monitor_service import parse_stock_input
from web.utils.db_helper import (
    list_wi_monitor_runs, get_wi_monitor_run, get_wi_monitor_results,
    get_wi_stock_history, delete_wi_monitor_run,
    list_triggered_signals, get_triggered_stats,
)
from web.utils.ui_components import render_alert_badge, render_alert_text, render_download_buttons
from web.utils.config_manager import (
    load_config, save_config, save_as_default, restore_default,
    has_default, list_backups, restore_from_backup,
)

st.title("📅 周线定投")

tab_manage, tab_db, tab_settings = st.tabs(["📋 定投管理", "🗄️ 定投数据库", "⚙️ 设置"])


# ══════════════════════════════════════════════════════
# Tab 1: 定投管理 (来源: 6_📅_周线定投.py)
# ══════════════════════════════════════════════════════
with tab_manage:
    st.subheader("周线定投监控")
    st.caption("管理周线B1定投策略的标的池，监控周线/日线KDJ信号")

    # ── 添加标的 ──
    st.subheader("添加标的")
    with st.form("add_wi_stock_form"):
        ac1, ac2, ac3, ac4 = st.columns(4)
        with ac1:
            new_code = st.text_input("标的代码 *", placeholder="510890")
        with ac2:
            new_name = st.text_input("标的名称", placeholder="低波红利ETF")
        with ac3:
            new_tags = st.text_input("标签", placeholder="可选，如 ETF/白酒")
        with ac4:
            new_notes = st.text_input("备注", placeholder="可选")
        submitted = st.form_submit_button("➕ 添加", use_container_width=True)
        if submitted and new_code:
            try:
                add_wi_pool_stock(new_code, name=new_name, tags=new_tags, notes=new_notes)
                st.success(f"已添加 {new_code}")
                st.rerun()
            except Exception as e:
                if "UNIQUE" in str(e):
                    st.warning(f"{new_code} 已在池中")
                else:
                    st.error(f"添加失败: {e}")

    st.divider()

    # ── 当前池 ──
    st.subheader("当前定投池")
    stocks = get_wi_pool_stocks()
    latest_results = get_latest_wi_results()

    if stocks:
        for s in stocks:
            col1, col2, col3, col4, col5, col6, col7, col8, col9, col10, col11 = st.columns([2, 2, 1, 1.2, 1.2, 1.2, 1.2, 1.2, 1.2, 1.5, 1])
            code = s["code"]
            latest = latest_results.get(code)

            with col1:
                st.text(code)
            with col2:
                st.text(s.get("name", ""))
            with col3:
                st.text(s.get("tags", ""))
            with col4:
                if latest:
                    st.metric("周线J", f"{latest['weekly_j']:.1f}")
                else:
                    st.caption("—")
            with col5:
                if latest:
                    st.metric("日线J", f"{latest['daily_j']:.1f}")
                else:
                    st.caption("—")
            with col6:
                if latest and latest.get("zxdq_value") is not None:
                    st.metric("白线", f"{latest['zxdq_value']:.2f}")
                else:
                    st.caption("—")
            with col7:
                if latest and latest.get("zxdkx_value") is not None:
                    st.metric("黄线", f"{latest['zxdkx_value']:.2f}")
                else:
                    st.caption("—")
            with col8:
                if latest and latest.get("ma27_value") is not None:
                    st.metric("MA27", f"{latest['ma27_value']:.2f}")
                else:
                    st.caption("—")
            with col9:
                if latest and latest.get("ma47_value") is not None:
                    st.metric("MA47", f"{latest['ma47_value']:.2f}")
                else:
                    st.caption("—")
            with col10:
                if latest:
                    st.markdown(render_alert_badge(latest["alert_level"]),
                                unsafe_allow_html=True)
                else:
                    st.caption("尚未运行")
            with col11:
                if st.button("删除", key=f"wi_del_{code}"):
                    remove_wi_pool_stock(code)
                    st.success(f"已删除 {code}")
                    st.rerun()

        st.caption(f"共 {len(stocks)} 只标的")
    else:
        st.info("定投池为空")

    st.divider()

    # ── 批量导入 ──
    with st.expander("📋 批量导入"):
        import_text = st.text_area(
            "输入标的（每行一个，支持 '510890 低波红利ETF' 或纯 '510890'）",
            height=150,
            placeholder="510890 低波红利ETF\n000423 东阿阿胶\n600519 贵州茅台",
        )
        if st.button("📥 导入"):
            parsed = parse_stock_input(import_text)
            if parsed:
                count = import_wi_pool_stocks_batch(parsed)
                st.success(f"成功导入 {count} 只标的")
                st.rerun()
            else:
                st.warning("未识别到有效标的代码")

    # ── 手动触发 ──
    st.divider()
    st.subheader("手动执行")
    if st.button("🚀 立即执行周线定投监控", use_container_width=True, type="primary"):
        with st.spinner("正在执行监控，请稍候..."):
            try:
                result = trigger_weekly_invest_run()
                if result.get("status") == "empty":
                    st.warning("定投池为空，请先添加标的")
                elif result.get("status") == "no_data":
                    st.warning("所有标的均无有效数据")
                else:
                    st.success("监控执行完成！")
                    c1, c2, c3, c4, c5, c6 = st.columns(6)
                    with c1:
                        st.metric("池大小", result.get("pool_size", "?"))
                    with c2:
                        st.metric("橙色强信号", result.get("orange_count", 0))
                    with c3:
                        st.metric("黄色弱信号", result.get("yellow_count", 0))
                    with c4:
                        st.metric("蓝色熊转牛", result.get("blue_count", 0))
                    with c5:
                        st.metric("紫色牛转熊", result.get("purple_count", 0))
                    with c6:
                        st.metric("灰色白线下行", result.get("grey_count", 0))
                    st.rerun()
            except Exception as e:
                st.error(f"执行失败: {e}")


# ══════════════════════════════════════════════════════
# Tab 2: 定投数据库 (来源: 7_📅_定投数据库.py)
# ══════════════════════════════════════════════════════
with tab_db:
    st.subheader("定投数据库")
    st.caption("查看周线定投监控历史结果")

    view_mode = st.radio("查看方式", ["触发历史总表", "按运行查看", "按标的查看"], horizontal=True)

    # 触发历史总表（新增，默认视图）
    if view_mode == "触发历史总表":
        col1, col2, col3 = st.columns(3)
        with col1:
            filter_code = st.text_input("筛选标的代码", placeholder="留空显示全部")
        with col2:
            filter_level = st.multiselect(
                "告警级别",
                ["orange", "yellow", "blue", "purple"],
                default=["orange", "yellow", "blue", "purple"],
                format_func=render_alert_text,
            )
        with col3:
            limit = st.slider("显示条数", 10, 500, 100, step=10)

        signals = list_triggered_signals(
            limit=limit,
            code=filter_code if filter_code else None,
        )
        # 客户端二次筛选
        if filter_level:
            signals = [s for s in signals if s["alert_level"] in filter_level]

        if signals:
            df = pd.DataFrame(signals)
            display_cols = ["triggered_at", "code", "name", "alert_level",
                            "weekly_j", "daily_j", "close_price",
                            "zxdq_value", "zxdkx_value", "yellow_white_status",
                            "ma27_value", "ma47_value", "bull_bear_desc",
                            "weekly_j_percentile", "daily_j_percentile"]
            df_display = df[[c for c in display_cols if c in df.columns]].copy()
            col_labels = {
                "triggered_at": "触发时间", "code": "代码", "name": "名称",
                "alert_level": "告警级别", "weekly_j": "周线J", "daily_j": "日线J",
                "close_price": "收盘价",
                "zxdq_value": "白线", "zxdkx_value": "黄线", "yellow_white_status": "黄白状态",
                "ma27_value": "MA27", "ma47_value": "MA47",
                "bull_bear_desc": "信号描述", "weekly_j_percentile": "周线J分位",
                "daily_j_percentile": "日线J分位",
            }
            df_display.rename(columns=col_labels, inplace=True)
            df_display["告警级别"] = df_display["告警级别"].apply(render_alert_text)
            st.dataframe(df_display, use_container_width=True, hide_index=True)

            # 导出
            render_download_buttons(signals, prefix="triggered_signals")

            # 统计
            stats = get_triggered_stats()
            with st.expander("📊 触发统计"):
                sc1, sc2 = st.columns(2)
                with sc1:
                    st.write("按标的统计")
                    if stats["by_code"]:
                        st.dataframe(
                            pd.DataFrame(stats["by_code"]),
                            use_container_width=True, hide_index=True,
                        )
                with sc2:
                    st.write("按告警级别统计")
                    st.json(stats["by_level"])
        else:
            st.info("暂无触发记录")

    # 按运行查看
    elif view_mode == "按运行查看":
        runs = list_wi_monitor_runs(limit=100)

        if not runs:
            st.info("暂无监控运行记录")
        else:
            run_options = {
                f"#{r['id']} — {r.get('run_date', '')} {r.get('run_time', '')} "
                f"(🟠{r.get('orange_count', 0)} 🟡{r.get('yellow_count', 0)} "
                f"🔵{r.get('blue_count', 0)} 🟣{r.get('purple_count', 0)} "
                f"⚪{r.get('grey_count', 0)})": r["id"]
                for r in runs
            }
            selected_label = st.selectbox("选择监控运行", list(run_options.keys()))
            selected_run_id = run_options[selected_label]

            run_info = get_wi_monitor_run(selected_run_id)
            if not run_info:
                st.error("未找到运行记录")
            else:
                # 运行信息
                c1, c2, c3, c4, c5, c6 = st.columns(6)
                with c1:
                    st.metric("运行ID", run_info["id"])
                with c2:
                    st.metric("日期", f"{run_info.get('run_date', '')} {run_info.get('run_time', '')}")
                with c3:
                    st.metric("池大小", run_info.get("pool_size", 0))
                with c4:
                    st.metric("橙色强信号", run_info.get("orange_count", 0))
                with c5:
                    st.metric("黄色弱信号", run_info.get("yellow_count", 0))
                with c6:
                    st.metric("灰色白线下行", run_info.get("grey_count", 0))

                # 结果数据
                results = get_wi_monitor_results(selected_run_id)
                if results:
                    # 筛选
                    alert_filter = st.multiselect(
                        "告警级别",
                        ["orange", "yellow", "blue", "purple", "grey", "none"],
                        default=["orange", "yellow", "blue", "purple", "grey", "none"],
                        format_func=render_alert_text
                    )

                    filtered = [r for r in results if r.get("alert_level") in alert_filter] if alert_filter else results

                    if filtered:
                        df = pd.DataFrame(filtered)
                        display_cols = ["code", "name", "close_price", "weekly_j", "daily_j", "alert_level",
                                        "zxdq_value", "zxdkx_value",
                                        "ma27_value", "ma47_value", "bull_bear_desc",
                                        "weekly_j_percentile", "daily_j_percentile"]
                        df_display = df[[c for c in display_cols if c in df.columns]].copy()
                        df_display.columns = ["代码", "名称", "收盘价", "周线J", "日线J", "告警级别",
                                              "白线", "黄线",
                                              "MA27", "MA47", "信号描述", "周线J分位", "日线J分位"]
                        df_display["告警级别"] = df_display["告警级别"].apply(render_alert_text)
                        st.dataframe(df_display, use_container_width=True, hide_index=True)

                        # 导出
                        render_download_buttons(filtered, prefix=f"weekly_invest_{selected_run_id}")
                    else:
                        st.info("无匹配结果")
                else:
                    st.info("本次运行无结果")

                # 删除按钮
                if st.button("🗑️ 删除本次运行记录", use_container_width=True, type="secondary"):
                    delete_wi_monitor_run(selected_run_id)
                    st.success("已删除")
                    st.rerun()

    else:
        # 按标的查看
        st.subheader("按标的查看历史趋势")
        stock_code = st.text_input("输入标的代码（如 510890）")

        if stock_code:
            days = st.slider("查看天数", 7, 180, 60)
            history = get_wi_stock_history(stock_code, days=days)

            if history:
                df_h = pd.DataFrame(history)

                # KDJ J值走势图
                chart_data = df_h[["weekly_j", "daily_j"]].copy()
                st.subheader(f"{stock_code} — KDJ J值走势")
                st.line_chart(chart_data)

                # 详细数据
                df_display = df_h[["run_date", "run_time", "close_price", "weekly_j", "daily_j", "alert_level"]].copy()
                df_display.columns = ["日期", "时间", "收盘价", "周线J", "日线J", "告警级别"]
                df_display["告警级别"] = df_display["告警级别"].apply(render_alert_text)
                st.dataframe(df_display, use_container_width=True, hide_index=True)
            else:
                st.info(f"未找到 {stock_code} 的监控记录")


# ══════════════════════════════════════════════════════
# Tab 3: 设置 (来源: 1_⚙️_配置管理.py Tab4 周线定投)
# ══════════════════════════════════════════════════════
with tab_settings:
    st.subheader("周线定投配置 (weekly_invest.yaml)")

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

    cfg = load_config("weekly_invest")

    if cfg:
        # 调度
        st.markdown("#### 监控调度")
        sched = cfg.get("schedule", {})
        sch1, sch2, sch3, sch4 = st.columns(4)
        with sch1:
            wi_sched_enabled = st.checkbox("启用调度", value=bool(sched.get("enabled", True)),
                                           key="wi_sched_en")
        with sch2:
            wi_sched_hour = st.number_input("时", value=int(sched.get("hour", 15)),
                                            min_value=0, max_value=23, key="wi_sched_h")
        with sch3:
            wi_sched_min = st.number_input("分", value=int(sched.get("minute", 30)),
                                            min_value=0, max_value=59, key="wi_sched_m")
        with sch4:
            wi_sched_dow = st.text_input("星期", value=str(sched.get("day_of_week", "mon-fri")),
                                         key="wi_sched_dow")

        # 调度器状态显示
        from web.utils.scheduler_service import get_job_status
        job_status = get_job_status("weekly_invest")
        if job_status:
            next_run = job_status.get("next_run", "未调度")
            if wi_sched_enabled:
                st.info(f"调度器状态：已注册 | 下次执行: {next_run}")
            else:
                st.warning("调度器状态：已禁用")

        # 获取配置
        st.markdown("#### K线获取配置")
        from web.utils.config_manager import load_config as _load_fk
        _fk_cfg = _load_fk("fetch_kline")
        st.info(f"全局数据源: **{_fk_cfg.get('data_source', 'tencent')}** （在配置管理页面修改）")
        wi_fetch = cfg.get("fetch", {})
        fk1, fk2 = st.columns(2)
        with fk1:
            wi_fetch_start = st.text_input("开始日期", value=str(wi_fetch.get("start", "20240101")),
                                           key="wi_start")
        with fk2:
            wi_fetch_workers = st.number_input("并发线程", value=int(wi_fetch.get("workers", 8)),
                                               min_value=1, max_value=32, key="wi_workers")

        # 阈值
        st.markdown("#### KDJ 阈值配置")
        wi_thresh = cfg.get("thresholds", {})
        th1, th2, th3, th4 = st.columns(4)
        with th1:
            wi_weekly_j = st.number_input("周线J阈值", value=float(wi_thresh.get("weekly_j", 0)),
                                          min_value=-50.0, max_value=100.0, step=1.0,
                                          help="周线J值低于此值触发告警")
        with th2:
            wi_daily_j = st.number_input("日线J阈值", value=float(wi_thresh.get("daily_j", 0)),
                                         min_value=-50.0, max_value=100.0, step=1.0,
                                         help="日线J值低于此值作为辅助告警")
        with th3:
            wi_use_pct = st.checkbox("启用历史分位法",
                                     value=bool(wi_thresh.get("use_percentile", False)),
                                     help="J值在历史分布中的百分位也作为触发条件")
        with th4:
            wi_pct_threshold = st.number_input("分位阈值(%)",
                                               value=float(wi_thresh.get("percentile_threshold", 5)),
                                               min_value=1.0, max_value=50.0, step=1.0,
                                               help="J值百分位低于此值视为触发")

        # 牛熊转换检测
        st.markdown("#### 牛熊转换检测")
        wi_bb = cfg.get("bull_bear", {})
        bb1, bb2, bb3, bb4 = st.columns(4)
        with bb1:
            wi_bb_enabled = st.checkbox("启用牛熊检测",
                                        value=bool(wi_bb.get("enabled", True)),
                                        key="wi_bb_en")
        with bb2:
            wi_bb_ma27 = st.number_input("MA27周期",
                                         value=int(wi_bb.get("ma27_period", 27)),
                                         min_value=10, max_value=100,
                                         help="牛转熊：收盘跌破此MA触发紫色信号")
        with bb3:
            wi_bb_ma47 = st.number_input("MA47周期",
                                         value=int(wi_bb.get("ma47_period", 47)),
                                         min_value=20, max_value=200,
                                         help="熊转牛：收盘上穿此MA触发蓝色信号")
        with bb4:
            wi_bb_min_weeks = st.number_input("最少周线数",
                                              value=int(wi_bb.get("min_weeks", 50)),
                                              min_value=30, max_value=200,
                                              help="低于此数量不进行牛熊检测")

        # ★ 黄白线检测
        st.markdown("#### 黄白线检测")
        wi_yw = cfg.get("yellow_white", {})
        yw1, yw2, yw3, yw4, yw5 = st.columns(5)
        with yw1:
            wi_yw_enabled = st.checkbox("启用黄白线检测",
                                        value=bool(wi_yw.get("enabled", True)),
                                        help="白线<黄线时抑制买入信号，标记为灰色告警")
        with yw2:
            wi_yw_zxdq = st.number_input("白线周期(zxdq)",
                                         value=int(wi_yw.get("zxdq_span", 10)),
                                         min_value=5, max_value=30,
                                         help="白线EMA周期")
        with yw3:
            wi_yw_m1 = st.number_input("黄线MA1",
                                       value=int(wi_yw.get("zxdkx_m1", 14)),
                                       min_value=5, max_value=30)
        with yw4:
            wi_yw_m2 = st.number_input("黄线MA2",
                                       value=int(wi_yw.get("zxdkx_m2", 28)),
                                       min_value=10, max_value=60)
        with yw5:
            wi_yw_m3 = st.number_input("黄线MA3",
                                       value=int(wi_yw.get("zxdkx_m3", 57)),
                                       min_value=20, max_value=120)
        yw6, yw7, yw8 = st.columns(3)
        with yw6:
            wi_yw_m4 = st.number_input("黄线MA4",
                                       value=int(wi_yw.get("zxdkx_m4", 114)),
                                       min_value=50, max_value=250)

        # 数据库
        st.markdown("#### 数据库与存储")
        wi_db_cfg = cfg.get("database", {})
        st.text_input("数据库路径", value=str(wi_db_cfg.get("path", "./data/weekly_invest.db")), key="wi_db_path")

        # 通知渠道
        st.markdown("#### 通知渠道")
        wi_channels = cfg.get("notify", {}).get("channels", [])
        wi_edited_channels = []
        for i, ch in enumerate(wi_channels):
            ch_type = ch.get("type", "")
            with st.expander(f"渠道 {i+1}: {ch.get('name', ch_type)} ({ch_type})", expanded=False):
                nc1, nc2 = st.columns(2)
                with nc1:
                    ch_name = st.text_input("名称", value=str(ch.get("name", "")), key=f"wi_ch_name_{i}")
                    ch_enabled = st.checkbox("启用", value=bool(ch.get("enabled", True)), key=f"wi_ch_en_{i}")
                with nc2:
                    if ch_type == "email":
                        ch_email = st.text_input("邮箱", value=str(ch.get("email", "")), key=f"wi_ch_email_{i}")
                        ch_password = st.text_input("密码", value=str(ch.get("password", "")),
                                                    type="password", key=f"wi_ch_pwd_{i}")
                        ch_to = st.text_input("收件人(逗号分隔)",
                                              value=",".join(ch.get("to_emails", [])), key=f"wi_ch_to_{i}")
                        wi_edited_channels.append({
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
                                                type="password", key=f"wi_ch_webhook_{i}")
                        wi_edited_channels.append({
                            "type": ch_type, "name": ch_name,
                            "webhook_url": webhook, "enabled": ch_enabled,
                        })

        # 日志
        st.markdown("#### 日志")
        wi_log_cfg = cfg.get("logging", {})
        lc1, lc2 = st.columns(2)
        with lc1:
            wi_log_level = st.selectbox("日志级别", ["DEBUG", "INFO", "WARNING", "ERROR"],
                                        index=["DEBUG", "INFO", "WARNING", "ERROR"].index(wi_log_cfg.get("level", "INFO")),
                                        key="wi_log_level")
        with lc2:
            wi_log_file = st.text_input("日志文件",
                                        value=str(wi_log_cfg.get("file", "./data/logs/weekly_invest.log")),
                                        key="wi_log_file")

        # 保存逻辑
        if st.session_state.pop(f"_save_weekly_invest", False):
            new_cfg = {
                "schedule": {"enabled": wi_sched_enabled, "hour": wi_sched_hour,
                             "minute": wi_sched_min, "day_of_week": wi_sched_dow},
                "fetch": {"start": wi_fetch_start,
                          "end": wi_fetch.get("end", "today"), "workers": wi_fetch_workers},
                "thresholds": {"weekly_j": wi_weekly_j, "daily_j": wi_daily_j,
                               "use_percentile": wi_use_pct,
                               "percentile_threshold": wi_pct_threshold},
                "bull_bear": {
                    "enabled": wi_bb_enabled,
                    "ma27_period": wi_bb_ma27,
                    "ma47_period": wi_bb_ma47,
                    "min_weeks": wi_bb_min_weeks,
                },
                "yellow_white": {
                    "enabled": wi_yw_enabled,
                    "zxdq_span": wi_yw_zxdq,
                    "zxdkx_m1": wi_yw_m1,
                    "zxdkx_m2": wi_yw_m2,
                    "zxdkx_m3": wi_yw_m3,
                    "zxdkx_m4": wi_yw_m4,
                },
                "database": {"path": st.session_state.get("wi_db_path", "./data/weekly_invest.db")},
                "notify": {"channels": wi_edited_channels},
                "logging": {"level": wi_log_level, "file": wi_log_file},
            }
            try:
                save_config("weekly_invest", new_cfg)
                from web.utils.scheduler_service import reload_scheduler
                reload_scheduler()
                st.success("配置已保存，调度器已重新加载！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("weekly_invest")
    else:
        st.warning("未找到配置文件")
