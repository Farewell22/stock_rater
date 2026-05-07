# -*- coding: utf-8 -*-
"""
持仓助手 — 持仓管理、持仓数据库、持仓助手设置
"""
import sys
from datetime import datetime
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

from web.utils.position_helper_service import (
    get_ph_pool_stocks, add_ph_pool_stock, remove_ph_pool_stock,
    update_ph_position, get_ph_position,
    add_ph_transaction, list_ph_transactions,
    list_ph_closed_positions, get_ph_closed_stats,
    list_ph_analysis_runs, get_ph_analysis_run, delete_ph_analysis_run,
    get_ph_analysis_results, get_ph_latest_results, get_ph_stock_history,
    trigger_position_helper_run,
)
from web.utils.ui_components import render_alert_badge, render_alert_text, render_download_buttons
from web.utils.config_manager import (
    load_config, save_config, save_as_default, restore_default,
    has_default, list_backups, restore_from_backup,
)

st.title("💼 持仓助手")

tab_manage, tab_db, tab_settings = st.tabs(["📋 持仓管理", "🗄️ 持仓数据库", "⚙️ 设置"])


# ══════════════════════════════════════════════════════
# Tab 1: 持仓管理
# ══════════════════════════════════════════════════════
with tab_manage:
    st.subheader("持仓管理")
    st.caption("管理持仓池，记录交易，执行持仓分析")

    # ── 添加持仓 ──
    st.subheader("添加持仓")
    with st.form("add_ph_position_form"):
        from datetime import date as _dt_date
        ac1, ac2, ac3, ac4, ac5, ac6, ac7 = st.columns(7)
        with ac1:
            new_code = st.text_input("代码 *", placeholder="000423")
        with ac2:
            new_name = st.text_input("名称", placeholder="东阿阿胶")
        with ac3:
            new_shares = st.number_input("数量", min_value=0, value=1000, step=100)
        with ac4:
            new_avg_cost = st.number_input("成本价", min_value=0.0, value=10.0, step=0.01)
        with ac5:
            new_hold_type = st.selectbox("方式", ["heavy", "wave"],
                                         format_func=lambda x: "重仓短线" if x == "heavy" else "分仓波段")
        with ac6:
            new_buy_date = st.date_input("买入日期", value=_dt_date.today(), key="ph_new_buy_date")
        with ac7:
            new_notes = st.text_input("备注", placeholder="可选")
        submitted = st.form_submit_button("➕ 添加", use_container_width=True)
        if submitted and new_code:
            try:
                buy_date_str = new_buy_date.strftime("%Y-%m-%d") if new_buy_date else ""
                add_ph_pool_stock(new_code, name=new_name, shares=new_shares,
                                  avg_cost=new_avg_cost, hold_type=new_hold_type,
                                  notes=new_notes, buy_date=buy_date_str)
                st.success(f"已添加持仓: {new_code}")
                st.rerun()
            except Exception as e:
                if "UNIQUE" in str(e):
                    st.warning(f"{new_code} 已在持仓池中")
                else:
                    st.error(f"添加失败: {e}")

    st.divider()

    # ── 当前持仓 ──
    st.subheader("当前持仓")
    positions = get_ph_pool_stocks()
    latest_results = get_ph_latest_results()
    latest_map = {r["code"]: r for r in latest_results}

    if positions:
        # 列标题
        col_headers = st.columns([1.5, 2, 1, 1.5, 1.5, 1.5, 1.5, 2, 3, 1])
        with col_headers[0]: st.caption("**代码**")
        with col_headers[1]: st.caption("**名称**")
        with col_headers[2]: st.caption("**数量**")
        with col_headers[3]: st.caption("**成本**")
        with col_headers[4]: st.caption("**方式**")
        with col_headers[5]: st.caption("**现价**")
        with col_headers[6]: st.caption("**涨跌%**")
        with col_headers[7]: st.caption("**砖型**")
        with col_headers[8]: st.caption("**建议**")
        # with col_headers[9]: st.caption("**操作**")  # 删除按钮不需要标题

        for p in positions:
            code = p["code"]
            latest = latest_map.get(code)
            col1, col2, col3, col4, col5, col6, col7, col8, col9, col10 = st.columns([1.5, 2, 1, 1.5, 1.5, 1.5, 1.5, 2, 3, 1])

            with col1:
                st.text(code)
            with col2:
                name = p.get("name", "")
                # 如果有告警，在名称旁显示告警级别
                if latest and latest.get("alert_level") and latest["alert_level"] != "none":
                    alert_badge = render_alert_badge(latest["alert_level"])
                    st.markdown(f"{name} {alert_badge}", unsafe_allow_html=True)
                else:
                    st.text(name)
            with col3:
                st.text(f"{p['shares']}股")
            with col4:
                st.text(f"@{p['avg_cost']:.2f}")
            with col5:
                type_badge = "🔴 重仓" if p["hold_type"] == "heavy" else "🟡 波段"
                st.markdown(type_badge)
            with col6:
                if latest:
                    st.metric("现价", f"{latest['current_price']:.2f}")
                else:
                    st.caption("—")
            with col7:
                if latest:
                    change_pct = latest.get("change_pct", 0)
                    color = "🟢" if change_pct >= 0 else "🔴"
                    st.markdown(f"{color} {change_pct:+.2f}%")
                else:
                    st.caption("—")
            with col8:
                if latest:
                    brick_trend = latest.get("brick_trend", "")
                    brick_suggestion = latest.get("brick_suggestion", "")
                    if brick_trend:
                        icon_map = {"红": "🔴", "绿": "🟢"}
                        trend_icons = "".join(icon_map.get(c, c) for c in brick_trend)
                        if brick_suggestion:
                            st.markdown(
                                f'<span title="{brick_suggestion}">{trend_icons}</span>',
                                unsafe_allow_html=True,
                            )
                        else:
                            st.markdown(trend_icons)
                    else:
                        st.caption("—")
                else:
                    st.caption("—")
            with col9:
                if latest and latest.get("action_suggestion"):
                    # 将分号分隔的建议换行显示
                    suggestions = latest["action_suggestion"].split("; ")
                    for sug in suggestions:
                        st.caption(sug)
                else:
                    st.caption("—")
            with col10:
                if st.button("删除", key=f"ph_del_{code}"):
                    remove_ph_pool_stock(code)
                    st.success(f"已删除 {code}")
                    st.rerun()

        st.caption(f"共 {len(positions)} 只持仓")
    else:
        st.info("持仓池为空")

    st.divider()

    # ── 交易记录 ──
    with st.expander("📝 添加交易记录"):
        trans_code = st.text_input("股票代码", placeholder="000423", key="trans_code")
        trans_type = st.selectbox("交易类型", ["buy", "sell"],
                                   format_func=lambda x: "买入" if x == "buy" else "卖出",
                                   key="trans_type")
        tc1, tc2, tc3, tc4 = st.columns(4)
        with tc1:
            trans_price = st.number_input("成交价格", min_value=0.0, value=10.0, step=0.01, key="trans_price")
        with tc2:
            trans_shares = st.number_input("成交数量", min_value=1, value=100, step=100, key="trans_shares")
        with tc3:
            trans_date = st.text_input("成交日期", value="2024-01-15", key="trans_date")
        with tc4:
            trans_notes = st.text_input("备注", key="trans_notes")

        if st.button("📥 添加交易记录", key="add_trans_btn"):
            if trans_code:
                try:
                    result = add_ph_transaction(trans_code, trans_type, trans_price,
                                                trans_shares, trans_date, trans_notes)
                    type_name = "买入" if trans_type == "buy" else "卖出"
                    if result.get("closed"):
                        st.success(f"已添加{type_name}记录并触发清仓: {trans_code}")
                    else:
                        st.success(f"已添加{type_name}记录: {trans_code}，当前持仓 {result['shares']}股")
                    st.rerun()
                except Exception as e:
                    st.error(f"添加失败: {e}")
            else:
                st.warning("请输入股票代码")

    # ── 手动触发 ──
    st.divider()
    st.subheader("手动执行")
    if st.button("🚀 立即执行持仓分析", use_container_width=True, type="primary"):
        with st.spinner("正在执行分析，请稍候..."):
            try:
                result = trigger_position_helper_run()
                if result.get("status") == "empty":
                    st.warning("持仓池为空，请先添加持仓")
                elif result.get("status") == "no_data":
                    st.warning("所有持仓均无有效数据")
                elif result.get("status") == "skipped_non_trading_day":
                    st.info("今日非交易日，跳过分析")
                else:
                    st.success("分析执行完成！")
                    c1, c2, c3, c4 = st.columns(4)
                    with c1:
                        st.metric("池大小", result.get("pool_size", "?"))
                    with c2:
                        st.metric("紧急", result.get("urgent_count", 0))
                    with c3:
                        st.metric("预警", result.get("warning_count", 0))
                    with c4:
                        st.metric("总告警", result.get("alert_count", 0))
                    st.rerun()
            except Exception as e:
                st.error(f"执行失败: {e}")


# ══════════════════════════════════════════════════════
# Tab 2: 持仓数据库
# ══════════════════════════════════════════════════════
with tab_db:
    st.subheader("持仓数据库")
    st.caption("查看分析历史、清仓记录、个股分析")

    view_mode = st.radio("查看方式", ["分析历史", "已清仓记录", "个股分析"], horizontal=True)

    # 分析历史
    if view_mode == "分析历史":
        runs = list_ph_analysis_runs(limit=100)

        if not runs:
            st.info("暂无分析运行记录")
        else:
            run_options = {
                f"#{r['id']} — {r.get('run_date', '')} {r.get('run_time', '')} "
                f"(🔴{r.get('summary_json', {}).get('urgent_count', 0)} "
                f"🟡{r.get('summary_json', {}).get('warning_count', 0)})": r["id"]
                for r in runs
            }
            selected_label = st.selectbox("选择分析运行", list(run_options.keys()))
            selected_run_id = run_options[selected_label]

            run_info = get_ph_analysis_run(selected_run_id)
            if not run_info:
                st.error("未找到运行记录")
            else:
                # 运行信息
                c1, c2, c3, c4 = st.columns(4)
                with c1:
                    st.metric("运行ID", run_info["id"])
                with c2:
                    st.metric("时间", f"{run_info.get('run_date', '')} {run_info.get('run_time', '')}")
                with c3:
                    st.metric("池大小", run_info.get("pool_size", 0))
                with c4:
                    st.metric("告警数", run_info.get("alert_count", 0))

                # 结果数据
                results = get_ph_analysis_results(selected_run_id)
                if results:
                    alert_filter = st.multiselect(
                        "告警级别",
                        ["urgent", "warning", "info", "none"],
                        default=["urgent", "warning", "info", "none"],
                        format_func=render_alert_text,
                    )

                    filtered = [r for r in results if r.get("alert_level") in alert_filter] if alert_filter else results

                    if filtered:
                        df = pd.DataFrame(filtered)
                        display_cols = ["code", "name", "shares", "avg_cost", "current_price",
                                        "change_pct", "market_value", "profit_loss", "hold_type",
                                        "zxdq", "zxdkx", "trend_status", "candle_patterns", "pattern_suggestion",
                                        "brick_trend", "brick_suggestion",
                                        "alert_level", "alert_reason", "action_suggestion"]
                        df_display = df[[c for c in display_cols if c in df.columns]].copy()
                        df_display.columns = ["代码", "名称", "数量", "成本", "现价", "涨跌%", "市值",
                                            "盈亏", "方式", "白线", "黄线", "趋势", "K线形态", "K线建议",
                                            "砖型趋势", "砖型建议", "级别", "原因", "建议"]
                        df_display["级别"] = df_display["级别"].apply(render_alert_text)
                        # 砖型趋势中文化 → 图标
                        df_display["砖型趋势"] = df_display["砖型趋势"].apply(
                            lambda x: "".join({"红": "🔴", "绿": "🟢"}.get(c, c) for c in str(x))
                        )
                        # 趋势状态中文化
                        trend_map = {"uptrend": "涨", "downtrend": "跌", "consolidation": "震荡"}
                        df_display["趋势"] = df_display["趋势"].map(trend_map).fillna(df_display["趋势"])
                        st.dataframe(df_display, use_container_width=True, hide_index=True)

                        # 导出
                        render_download_buttons(filtered, prefix=f"position_helper_{selected_run_id}")
                    else:
                        st.info("无匹配结果")
                else:
                    st.info("本次运行无结果")

                # 删除按钮
                if st.button("🗑️ 删除本次运行记录", use_container_width=True, type="secondary"):
                    delete_ph_analysis_run(selected_run_id)
                    st.success("已删除")
                    st.rerun()

    # 已清仓记录
    elif view_mode == "已清仓记录":
        closed = list_ph_closed_positions(limit=100)

        if not closed:
            st.info("暂无清仓记录")
        else:
            # 统计
            stats = get_ph_closed_stats()
            sc1, sc2, sc3 = st.columns(3)
            with sc1:
                st.metric("总清仓数", stats.get("total", {}).get("count", 0))
            with sc2:
                total_pl = stats.get("total", {}).get("total_pl", 0)
                st.metric("总盈亏金额", f"{total_pl:.2f}")
            with sc3:
                total_pl_pct = stats.get("total", {}).get("total_pl_pct", 0)
                st.metric("总盈亏比例", f"{total_pl_pct:.2f}%")

            # 按方式统计
            with st.expander("📊 按持仓方式统计"):
                by_type = stats.get("by_type", [])
                if by_type:
                    df_stats = pd.DataFrame(by_type)
                    df_stats.columns = ["方式", "数量", "总盈亏", "胜出数"]
                    df_stats["方式"] = df_stats["方式"].apply(lambda x: "重仓短线" if x == "heavy" else "分仓波段")
                    st.dataframe(df_stats, use_container_width=True, hide_index=True)

            # 详细记录
            df_closed = pd.DataFrame(closed)
            display_cols = ["code", "name", "hold_type", "first_buy_date", "close_date",
                            "hold_days", "total_buy_amount", "total_sell_amount",
                            "profit_loss", "profit_loss_pct"]
            df_display = df_closed[[c for c in display_cols if c in df_closed.columns]].copy()
            df_display.columns = ["代码", "名称", "方式", "买入日期", "清仓日期",
                                 "天数", "买入金额", "卖出金额", "盈亏", "盈亏%"]
            df_display["方式"] = df_display["方式"].apply(lambda x: "重仓短线" if x == "heavy" else "分仓波段")
            # 盈亏着色
            def _color_pl(val):
                color = "green" if val >= 0 else "red"
                return f"color: {color}"

            df_display["盈亏"] = df_display["盈亏"].apply(lambda x: f"{x:.2f}")
            df_display["盈亏%"] = df_display["盈亏%"].apply(lambda x: f"{x:.2f}%")
            st.dataframe(df_display, use_container_width=True, hide_index=True)

    # 个股分析
    else:
        st.subheader("个股分析历史")
        stock_code = st.text_input("输入股票代码（如 000423）")

        if stock_code:
            days = st.slider("查看天数", 7, 180, 60)
            history = get_ph_stock_history(stock_code, days=days)

            if history:
                df_h = pd.DataFrame(history)

                # 价格与知行线走势图
                chart_data = df_h[["current_price", "zxdq", "zxdkx"]].copy()
                chart_data.columns = ["价格", "白线", "黄线"]
                st.subheader(f"{stock_code} — 价格与知行线")
                st.line_chart(chart_data)

                # 详细数据
                df_display = df_h[["run_date", "run_time", "current_price", "change_pct",
                                "zxdq", "zxdkx", "trend_status", "candle_patterns", "pattern_suggestion",
                                "alert_level", "alert_reason"]].copy()
                df_display.columns = ["日期", "时间", "现价", "涨跌%", "白线", "黄线", "趋势", "K线形态", "K线建议", "级别", "原因"]
                df_display["级别"] = df_display["级别"].apply(render_alert_text)
                # 趋势状态中文化
                trend_map = {"uptrend": "涨", "downtrend": "跌", "consolidation": "震荡"}
                df_display["趋势"] = df_display["趋势"].map(trend_map).fillna(df_display["趋势"])
                st.dataframe(df_display, use_container_width=True, hide_index=True)
            else:
                st.info(f"未找到 {stock_code} 的分析记录")


# ══════════════════════════════════════════════════════
# Tab 3: 设置
# ══════════════════════════════════════════════════════
with tab_settings:
    st.subheader("持仓助手配置 (position_helper.yaml)")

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

    cfg = load_config("position_helper")

    if cfg:
        # 调度
        st.markdown("#### 监控调度")
        sched = cfg.get("schedule", {})
        sch1, sch2, sch3, sch4 = st.columns(4)
        with sch1:
            ph_sched_enabled = st.checkbox("启用调度", value=bool(sched.get("enabled", True)),
                                           key="ph_sched_en")
        with sch2:
            ph_sched_hour = st.number_input("时", value=int(sched.get("hour", 15)),
                                            min_value=0, max_value=23, key="ph_sched_h")
        with sch3:
            ph_sched_min = st.number_input("分", value=int(sched.get("minute", 30)),
                                            min_value=0, max_value=59, key="ph_sched_m")
        with sch4:
            ph_sched_dow = st.text_input("星期", value=str(sched.get("day_of_week", "mon-fri")),
                                         key="ph_sched_dow")

        # 调度器状态显示
        from web.utils.scheduler_service import get_job_status, is_within_time_ranges
        job_status = get_job_status("position_helper")
        if job_status:
            next_run = job_status.get("next_run", "未调度")
            if ph_sched_enabled:
                st.info(f"📅 定时调度：已注册 | 下次执行: {next_run}")
            else:
                st.warning("📅 定时调度：已禁用")

        # ── 间隔执行配置 ──
        st.markdown("#### 间隔执行")
        st.caption("在交易时段内按固定间隔自动执行持仓监控")
        ph_interval = sched.get("interval", {})
        ie1, ie2 = st.columns([1, 3])
        with ie1:
            ph_interval_enabled = st.checkbox("启用间隔执行",
                                              value=bool(ph_interval.get("enabled", False)),
                                              key="ph_interval_en")
        with ie2:
            default_minutes = int(ph_interval.get("minutes", 5))
            ph_interval_minutes = st.number_input("执行间隔（分钟）",
                                                   value=default_minutes,
                                                   min_value=1, max_value=120, step=1,
                                                   key="ph_interval_min")

        # 时间段配置
        st.caption("执行时间段（仅在以下时间段内触发）：")
        saved_ranges = ph_interval.get("time_ranges", [["09:30", "11:30"], ["13:00", "15:00"]])

        # 用 session_state 维护时间段数量
        range_count_key = "ph_range_count"
        if range_count_key not in st.session_state:
            st.session_state[range_count_key] = max(len(saved_ranges), 1)

        ph_interval_ranges = []
        for i in range(st.session_state[range_count_key]):
            cols = st.columns([3, 3, 1])
            with cols[0]:
                default_start = saved_ranges[i][0] if i < len(saved_ranges) else "09:30"
                start_val = datetime.strptime(default_start, "%H:%M").time()
                start = st.time_input(f"开始 {i+1}", value=start_val, key=f"ph_rs_{i}")
            with cols[1]:
                default_end = saved_ranges[i][1] if i < len(saved_ranges) else ("11:30" if i == 0 else "15:00")
                end_val = datetime.strptime(default_end, "%H:%M").time()
                end = st.time_input(f"结束 {i+1}", value=end_val, key=f"ph_re_{i}")
            with cols[2]:
                if st.button("✕", key=f"ph_rd_{i}"):
                    st.session_state[range_count_key] -= 1
                    st.rerun()
            ph_interval_ranges.append([start.strftime("%H:%M"), end.strftime("%H:%M")])

        if st.button("+ 添加时间段", key="ph_add_range"):
            st.session_state[range_count_key] += 1
            st.rerun()

        # 间隔任务状态
        if ph_interval_enabled:
            interval_status = get_job_status("position_helper_interval")
            if interval_status:
                next_iv = interval_status.get("next_run", "未调度")
                st.info(f"⏱️ 间隔调度：已注册 | 每{ph_interval_minutes}分钟 | 下次执行: {next_iv}")
            else:
                st.info("⏱️ 间隔调度：已保存配置后自动生效")
        else:
            st.caption("⏱️ 间隔调度：未启用")

        # 获取配置
        st.markdown("#### K线获取配置")
        from web.utils.config_manager import load_config as _load_fk
        _fk_cfg = _load_fk("fetch_kline")
        st.info(f"全局数据源: **{_fk_cfg.get('data_source', 'tencent')}** （在配置管理页面修改）")
        ph_fetch = cfg.get("fetch", {})
        fk1, fk2 = st.columns(2)
        with fk1:
            ph_fetch_start = st.text_input("开始日期", value=str(ph_fetch.get("start", "20240101")),
                                           key="ph_start",
                                           help="需要至少120个交易日的历史数据用于知行线MA114计算")
        with fk2:
            ph_fetch_workers = st.number_input("并发线程", value=int(ph_fetch.get("workers", 8)),
                                               min_value=1, max_value=32, key="ph_workers")

        # 重仓短线配置
        st.markdown("#### 重仓短线配置")
        ph_heavy = cfg.get("heavy_position", {})
        hv1, hv2 = st.columns(2)
        with hv1:
            ph_stable_thresh = st.number_input("平稳票涨幅阈值(%)",
                                               value=float(ph_heavy.get("profit_threshold_stable", 3.0)),
                                               min_value=0.0, max_value=50.0, step=0.5,
                                               help="达到此涨幅提醒减仓",
                                               key="ph_stable_thresh")
        with hv2:
            ph_volatile_thresh = st.number_input("波动票涨幅阈值(%)",
                                                 value=float(ph_heavy.get("profit_threshold_volatile", 7.0)),
                                                 min_value=0.0, max_value=50.0, step=0.5,
                                                 help="达到此涨幅提醒减仓",
                                                 key="ph_volatile_thresh")

        # 分仓波段配置
        st.markdown("#### 分仓波段配置（知行线）")
        ph_wave = cfg.get("wave_position", {})
        wv1, wv2, wv3 = st.columns(3)
        with wv1:
            ph_zxdq_span = st.number_input("白线 EMA 周期",
                                           value=int(ph_wave.get("zxdq_span", 10)),
                                           min_value=2, max_value=50, key="ph_zxdq_span")
        with wv2:
            ph_zxdkx_m1 = st.number_input("MA1",
                                            value=int(ph_wave.get("zxdkx_m1", 14)),
                                            min_value=5, max_value=50, key="ph_zxdkx_m1")
        with wv3:
            ph_confirm_bars = st.number_input("黄线确认根数",
                                              value=int(ph_wave.get("confirm_bars", 2)),
                                              min_value=1, max_value=5, key="ph_confirm_bars")

        # K线形态
        st.markdown("#### K线形态分析")
        ph_candle = cfg.get("candlestick", {})
        ph_candle_enabled = st.checkbox("启用K线形态分析",
                                        value=bool(ph_candle.get("enabled", True)),
                                        key="ph_candle_en")

        # 数据库
        st.markdown("#### 数据库与存储")
        ph_db_cfg = cfg.get("database", {})
        st.text_input("数据库路径", value=str(ph_db_cfg.get("path", "./data/position_helper.db")), key="ph_db_path")

        # 通知渠道
        st.markdown("#### 通知渠道")
        ph_channels = cfg.get("notify", {}).get("channels", [])
        ph_edited_channels = []
        for i, ch in enumerate(ph_channels):
            ch_type = ch.get("type", "")
            with st.expander(f"渠道 {i+1}: {ch.get('name', ch_type)} ({ch_type})", expanded=False):
                nc1, nc2 = st.columns(2)
                with nc1:
                    ch_name = st.text_input("名称", value=str(ch.get("name", "")), key=f"ph_ch_name_{i}")
                    ch_enabled = st.checkbox("启用", value=bool(ch.get("enabled", True)), key=f"ph_ch_en_{i}")
                with nc2:
                    if ch_type == "email":
                        ch_email = st.text_input("邮箱", value=str(ch.get("email", "")), key=f"ph_ch_email_{i}")
                        ch_password = st.text_input("密码", value=str(ch.get("password", "")),
                                                    type="password", key=f"ph_ch_pwd_{i}")
                        ch_to = st.text_input("收件人(逗号分隔)",
                                              value=",".join(ch.get("to_emails", [])), key=f"ph_ch_to_{i}")
                        ph_edited_channels.append({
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
                                                type="password", key=f"ph_ch_webhook_{i}")
                        ph_edited_channels.append({
                            "type": ch_type, "name": ch_name,
                            "webhook_url": webhook, "enabled": ch_enabled,
                        })

        # 日志
        st.markdown("#### 日志")
        ph_log_cfg = cfg.get("logging", {})
        lc1, lc2 = st.columns(2)
        with lc1:
            ph_log_level = st.selectbox("日志级别", ["DEBUG", "INFO", "WARNING", "ERROR"],
                                        index=["DEBUG", "INFO", "WARNING", "ERROR"].index(ph_log_cfg.get("level", "INFO")),
                                        key="ph_log_level")
        with lc2:
            ph_log_file = st.text_input("日志文件",
                                        value=str(ph_log_cfg.get("file", "./data/logs/position_helper.log")),
                                        key="ph_log_file")

        # 保存逻辑
        if st.session_state.pop(f"_save_position_helper", False):
            new_cfg = {
                "schedule": {"enabled": ph_sched_enabled, "hour": ph_sched_hour,
                             "minute": ph_sched_min, "day_of_week": ph_sched_dow,
                             "interval": {"enabled": ph_interval_enabled,
                                          "minutes": ph_interval_minutes,
                                          "time_ranges": ph_interval_ranges}},
                "fetch": {"start": ph_fetch_start,
                          "end": ph_fetch.get("end", "today"), "workers": ph_fetch_workers},
                "heavy_position": {"profit_threshold_stable": ph_stable_thresh,
                                   "profit_threshold_volatile": ph_volatile_thresh},
                "wave_position": {"zxdq_span": ph_zxdq_span, "zxdkx_m1": ph_zxdkx_m1,
                                  "zxdkx_m2": ph_wave.get("zxdkx_m2", 28),
                                  "zxdkx_m3": ph_wave.get("zxdkx_m3", 57),
                                  "zxdkx_m4": ph_wave.get("zxdkx_m4", 114),
                                  "confirm_bars": ph_confirm_bars},
                "candlestick": {"enabled": ph_candle_enabled},
                "database": {"path": st.session_state.get("ph_db_path", "./data/position_helper.db")},
                "notify": {"channels": ph_edited_channels},
                "logging": {"level": ph_log_level, "file": ph_log_file},
            }
            try:
                save_config("position_helper", new_cfg)
                from web.utils.scheduler_service import reload_scheduler
                reload_scheduler()
                st.success("配置已保存，调度器已重新加载！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("position_helper")
    else:
        st.warning("未找到配置文件")
