# -*- coding: utf-8 -*-
"""
大盘云图 — A股/美股市场云图展示、历史查询、数据导出
"""
import sys
from datetime import date as _dt_date, timedelta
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

from web.utils.market_cloud_service import (
    get_latest_cloud, get_cloud_detail, list_snapshots,
    trigger_cloud_fetch, export_cloud_csv, export_cloud_xlsx, export_cloud_zip,
)
from web.utils.db_helper import list_cloud_snapshots, delete_cloud_snapshot
from web.utils.config_manager import (
    load_config, save_config, save_as_default, restore_default,
    has_default, list_backups, restore_from_backup,
)
from web.utils.ai_analyst_service import (
    get_latest_report, list_reports, get_report_detail, get_cost_summary,
    trigger_manual_analysis, delete_report_by_type_and_date, trigger_regenerate_analysis,
)

st.title("☁️ 大盘云图")

tab_a, tab_us, tab_history, tab_export, tab_ai, tab_settings = st.tabs([
    "🇨🇳 A股云图", "🇺🇸 美股云图", "📅 历史查询", "📥 数据导出", "🤖 AI解读", "⚙️ 设置"
])


# ══════════════════════════════════════════════════════
# 辅助函数
# ══════════════════════════════════════════════════════

def _render_snapshot_overview(snapshot: dict) -> None:
    """渲染快照概览指标卡片。"""
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    with c1:
        st.metric("个股总数", snapshot.get("stock_count", 0))
    with c2:
        st.metric("板块数", snapshot.get("sector_count", 0))
    with c3:
        st.metric("上涨", snapshot.get("up_count", 0))
    with c4:
        st.metric("下跌", snapshot.get("down_count", 0))
    with c5:
        st.metric("涨停", snapshot.get("limit_up_count", 0))
    with c6:
        st.metric("跌停", snapshot.get("limit_down_count", 0))
    st.caption(f"快照时间: {snapshot.get('snapshot_time', '-')}")


_US_SECTOR_CN = {
    "Communication Services": "通信服务",
    "Consumer Discretionary": "可选消费",
    "Consumer Staples": "日常消费",
    "Energy": "能源",
    "Financials": "金融",
    "Health Care": "医疗保健",
    "Industrials": "工业",
    "Information Technology": "信息技术",
    "Materials": "原材料",
    "Real Estate": "房地产",
    "Utilities": "公用事业",
    "Other": "其他",
}


def _translate_sector_name(name: str) -> str:
    """为美股板块名称添加中文翻译（已翻译的跳过）。"""
    if "(" in name:
        return name
    cn = _US_SECTOR_CN.get(name, "")
    return f"{name}({cn})" if cn else name


def _render_sector_table(sectors: list[dict]) -> None:
    """渲染板块涨跌排行表格。"""
    if not sectors:
        st.info("暂无板块数据")
        return

    df = pd.DataFrame(sectors)
    # 美股板块名翻译
    if "sector_name" in df.columns:
        df["sector_name"] = df["sector_name"].apply(_translate_sector_name)
    df = df.rename(columns={
        "sector_name": "板块",
        "change_pct": "涨跌幅(%)",
        "stock_count": "个股数",
        "up_count": "上涨",
        "down_count": "下跌",
        "leading_stock": "领涨股",
    })
    display_cols = ["板块", "涨跌幅(%)", "个股数", "上涨", "下跌", "领涨股"]
    df = df[[c for c in display_cols if c in df.columns]]

    # 颜色编码
    def _color_pct(val):
        if pd.isna(val) or val == 0:
            return ""
        return "color: #ef4444" if val > 0 else "color: #22c55e"

    styled = df.style.applymap(_color_pct, subset=["涨跌幅(%)"] if "涨跌幅(%)" in df.columns else [])
    st.dataframe(styled, use_container_width=True, hide_index=True)


def _render_stock_distribution(stocks: list[dict]) -> None:
    """渲染个股涨跌分布统计。"""
    if not stocks:
        return

    df = pd.DataFrame(stocks)
    pcts = df["change_pct"].dropna()

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("涨幅>5%", len(pcts[pcts > 5]))
    with c2:
        st.metric("涨幅0~5%", len(pcts[(pcts > 0) & (pcts <= 5)]))
    with c3:
        st.metric("跌幅0~5%", len(pcts[(pcts < 0) & (pcts >= -5)]))
    with c4:
        st.metric("跌幅>5%", len(pcts[pcts < -5]))


# 颜色映射常量：红涨绿跌（中国惯例）
_COLORSCALE = [
    [0.0, "#15803d"],   # -5% 深绿
    [0.5, "#e5e7eb"],   #  0% 灰白
    [1.0, "#b91c1c"],   # +5% 深红
]


def _render_cloud_treemap(stocks: list[dict], sectors: list[dict], market: str, key: str = "treemap") -> None:
    """渲染 Plotly Treemap 云图。

    Args:
        stocks: 个股数据列表，包含 stock_code, stock_name, change_pct, price, market_cap, sector_name
        sectors: 板块数据列表，包含 sector_name, change_pct, market_cap, stock_count
        market: 市场类型 "A" 或 "US"
        key: Streamlit 唯一标识符，用于区分不同的图表实例
    """
    if not stocks:
        st.info("暂无个股数据，无法渲染云图")
        return

    try:
        import plotly.graph_objects as go
    except ImportError:
        st.error("请先安装 plotly: pip install plotly>=5.18.0")
        return

    # 检查是否所有股票的 market_cap 都为 0 或缺失（美股情况）
    use_equal_area = all(s.get("market_cap", 0) == 0 for s in stocks)

    # 使用对数缩放：保持相对大小，但压缩差异，避免小股票太小
    import math

    # 过滤掉市值小于100亿的公司（仅A股，美股无市值数据）
    MIN_CAP = 100  # 100亿
    filtered_stocks = []
    for s in stocks:
        cap = s.get("market_cap", 0)
        # 美股（无市值）或市值 >= 100亿 才显示
        if use_equal_area or cap >= MIN_CAP:
            filtered_stocks.append(s)

    if not filtered_stocks:
        st.info("过滤后无符合条件的个股（市值 >= 100亿）")
        return

    stocks = filtered_stocks  # 使用过滤后的数据

    # 先计算所有市值，用于对数缩放的归一化
    all_caps = [s.get("market_cap", 0) for s in stocks if not use_equal_area]
    if all_caps:
        max_cap = max(all_caps)
        min_cap = min(c for c in all_caps if c > 0)
        # 对数缩放系数
    else:
        max_cap = 1
        min_cap = 1

    # 先计算每个板块的 value 总和（个股层遍历时聚合）
    sector_values = {}  # sector_name -> sum of stock values
    sector_map = {s["sector_name"]: s for s in sectors}

    # 构建个股数据，同时聚合板块 value
    stock_labels = []
    stock_parents = []
    stock_values = []
    stock_colors = []
    stock_texts = []

    for s in stocks:
        # 个股标签：名称 + 涨跌幅（单行）
        change = s.get("change_pct", 0)
        stock_labels.append(f"{s['stock_name']} {change:+.1f}%")
        stock_parents.append(s["sector_name"])

        # A股使用市值比例，美股使用等面积
        if use_equal_area:
            v = 300  # 美股等面积，基础值加大
        else:
            cap = s.get("market_cap", 0)
            if cap <= 0:
                v = 500  # 最小值
            else:
                # 对数缩放：log(cap) 将指数差异压缩为线性差异
                # 映射到更大范围 [500, 8000]，让小股票也有足够面积
                log_cap = math.log(cap + 1)  # +1 避免 log(0)
                log_min = math.log(min_cap + 1)
                log_max = math.log(max_cap + 1)
                # 归一化到 [0, 1]，再映射到 [500, 8000]
                normalized = (log_cap - log_min) / (log_max - log_min + 1)
                v = 500 + normalized * 7500  # [500, 8000]  

        stock_values.append(v)
        # 聚合到板块
        sector_values[s["sector_name"]] = sector_values.get(s["sector_name"], 0) + v
        stock_colors.append(s.get("change_pct", 0))

        # 悬停信息
        price_str = f"{s['price']:.2f}" if s.get("price") else "-"
        cap_str = _format_market_cap(s.get("market_cap", 0)) if s.get("market_cap") else "-"
        hover_text = (
            f"代码: {s['stock_code']}\n"
            f"名称: {s['stock_name']}\n"
            f"涨跌: {s['change_pct']:+.2f}%\n"
            f"现价: {price_str}"
        )
        if cap_str != "-":
            hover_text += f"\n市值: {cap_str}"
        stock_texts.append(hover_text)

    # 统一放大（过滤掉小市值公司后，需要更大系数来补偿）
    scale_factor = 20  # 20 × 3 = 60，等比放大3倍
    stock_values = [v * scale_factor for v in stock_values]
    sector_values = {k: v * scale_factor for k, v in sector_values.items()}

    # 构建完整层次数据
    labels = ["大盘"]
    parents = [""]
    values = [sum(sector_values.values())]
    colors = [0]
    texts = [""]

    # 板块层
    for sec in sectors:
        labels.append(sec["sector_name"])
        parents.append("大盘")
        values.append(sector_values.get(sec["sector_name"], 0))
        colors.append(sec.get("change_pct", 0))
        texts.append(f"涨跌: {sec['change_pct']:+.2f}%\n个股数: {sec['stock_count']}")

    # 添加个股层
    labels.extend(stock_labels)
    parents.extend(stock_parents)
    values.extend(stock_values)
    colors.extend(stock_colors)
    texts.extend(stock_texts)

    fig = go.Figure(go.Treemap(
        labels=labels,
        parents=parents,
        values=values,
        marker=dict(
            colors=colors,
            colorscale=_COLORSCALE,
            cmid=0,
            cmin=-5,
            cmax=5,
            line=dict(color="black", width=1)
        ),
        text=texts,
        textinfo="label",
        hovertemplate="%{text}<extra></extra>",
        pathbar=dict(visible=False),
        tiling=dict(
            squarifyratio=1,  # 更激进地拉长方块以填充空间
            pad=0,
        ),
    ))

    fig.update_traces(
        textfont=dict(size=11),
        textposition="middle center",
    )

    fig.update_layout(
        margin=dict(t=5, l=2, r=2, b=2),
        height=900,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )

    st.plotly_chart(fig, use_container_width=True, key=key)


def _format_market_cap(cap: float) -> str:
    """格式化市值显示。"""
    if cap >= 100000000:
        return f"{cap / 100000000:.2f}亿"
    elif cap >= 10000:
        return f"{cap / 10000:.2f}万"
    else:
        return f"{cap:.0f}"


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
                st.success("已保存为默认配置")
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


# ══════════════════════════════════════════════════════
# Tab 1: A股云图
# ══════════════════════════════════════════════════════
with tab_a:
    st.subheader("A股大盘云图")

    col_btn, _ = st.columns([1, 3])
    with col_btn:
        if st.button("🔄 刷新A股云图", key="refresh_a", use_container_width=True):
            with st.spinner("正在抓取A股云图数据..."):
                result = trigger_cloud_fetch("A")
            if result.get("error"):
                st.error(f"抓取失败: {result['error']}")
            elif result.get("skipped"):
                st.info(f"跳过: {result.get('reason')}")
            else:
                st.success(f"抓取成功！共 {result.get('stock_count', 0)} 只个股")
                st.rerun()

    snapshot = get_latest_cloud("A")
    if snapshot:
        _render_snapshot_overview(snapshot)
        st.divider()

        # 云图渲染
        _render_cloud_treemap(
            snapshot.get("stocks", []),
            snapshot.get("sectors", []),
            "A",
            key="treemap_a"
        )
        st.divider()

        col_sec, col_dist = st.columns([2, 1])
        with col_sec:
            st.subheader("板块涨跌排行")
            _render_sector_table(snapshot.get("sectors", []))
        with col_dist:
            st.subheader("涨跌分布")
            _render_stock_distribution(snapshot.get("stocks", []))

        with st.expander("查看个股详情"):
            stocks = snapshot.get("stocks", [])
            if stocks:
                df = pd.DataFrame(stocks)
                if "sector" in df.columns:
                    df["sector"] = df["sector"].apply(_translate_sector_name)
                df = df.rename(columns={
                    "stock_code": "代码", "stock_name": "名称",
                    "change_pct": "涨跌幅(%)", "price": "现价",
                    "sector": "板块",
                })
                display_cols = [c for c in ["代码", "名称", "涨跌幅(%)", "现价", "板块"] if c in df.columns]
                st.dataframe(df[display_cols], use_container_width=True, hide_index=True)
    else:
        st.info("暂无A股云图数据，请点击刷新按钮抓取")


# ══════════════════════════════════════════════════════
# Tab 2: 美股云图
# ══════════════════════════════════════════════════════
with tab_us:
    st.subheader("美股大盘云图 (S&P 500)")

    col_btn, _ = st.columns([1, 3])
    with col_btn:
        if st.button("🔄 刷新美股云图", key="refresh_us", use_container_width=True):
            with st.spinner("正在抓取美股云图数据..."):
                result = trigger_cloud_fetch("US")
            if result.get("error"):
                st.error(f"抓取失败: {result['error']}")
            elif result.get("skipped"):
                st.info(f"跳过: {result.get('reason')}")
            else:
                st.success(f"抓取成功！共 {result.get('stock_count', 0)} 只个股")
                st.rerun()

    snapshot = get_latest_cloud("US")
    if snapshot:
        _render_snapshot_overview(snapshot)
        st.divider()

        # 云图渲染
        _render_cloud_treemap(
            snapshot.get("stocks", []),
            snapshot.get("sectors", []),
            "US",
            key="treemap_us"
        )
        st.divider()

        col_sec, col_dist = st.columns([2, 1])
        with col_sec:
            st.subheader("板块涨跌排行")
            _render_sector_table(snapshot.get("sectors", []))
        with col_dist:
            st.subheader("涨跌分布")
            _render_stock_distribution(snapshot.get("stocks", []))

        with st.expander("查看个股详情"):
            stocks = snapshot.get("stocks", [])
            if stocks:
                df = pd.DataFrame(stocks)
                if "sector" in df.columns:
                    df["sector"] = df["sector"].apply(_translate_sector_name)
                df = df.rename(columns={
                    "stock_code": "代码", "stock_name": "名称",
                    "change_pct": "涨跌幅(%)", "price": "现价",
                    "sector": "板块",
                })
                display_cols = [c for c in ["代码", "名称", "涨跌幅(%)", "板块"] if c in df.columns]
                st.dataframe(df[display_cols], use_container_width=True, hide_index=True)
    else:
        st.info("暂无美股云图数据，请点击刷新按钮抓取")


# ══════════════════════════════════════════════════════
# Tab 3: 历史查询
# ══════════════════════════════════════════════════════
with tab_history:
    st.subheader("历史云图查询")

    hc1, hc2 = st.columns(2)
    with hc1:
        hist_market = st.selectbox("选择市场", ["A", "US"],
                                    format_func=lambda x: "A股" if x == "A" else "美股",
                                    key="hist_market")
    with hc2:
        snapshots = list_cloud_snapshots(hist_market, limit=100)
        selected_id = None
        if snapshots:
            snap_options = {f"{s['snapshot_date']} {s['snapshot_time']} (#{s['id']})": s['id']
                           for s in snapshots}
            selected = st.selectbox("选择快照", list(snap_options.keys()), key="hist_snap")
            selected_id = snap_options[selected]
        else:
            st.info("暂无历史数据")

    if selected_id:
        detail = get_cloud_detail(selected_id)
        if detail:
            _render_snapshot_overview(detail)
            st.divider()

            # 云图渲染
            _render_cloud_treemap(
                detail.get("stocks", []),
                detail.get("sectors", []),
                hist_market,
                key=f"treemap_hist_{selected_id}"
            )
            st.divider()

            col_sec, col_dist = st.columns([2, 1])
            with col_sec:
                st.subheader("板块涨跌排行")
                _render_sector_table(detail.get("sectors", []))
            with col_dist:
                st.subheader("涨跌分布")
                _render_stock_distribution(detail.get("stocks", []))

            with st.expander("查看个股详情"):
                stocks = detail.get("stocks", [])
                if stocks:
                    df = pd.DataFrame(stocks)
                    if "sector" in df.columns:
                        df["sector"] = df["sector"].apply(_translate_sector_name)
                    df = df.rename(columns={
                        "stock_code": "代码", "stock_name": "名称",
                        "change_pct": "涨跌幅(%)", "price": "现价",
                        "sector": "板块",
                    })
                    display_cols = [c for c in ["代码", "名称", "涨跌幅(%)", "现价", "板块"] if c in df.columns]
                    st.dataframe(df[display_cols], use_container_width=True, hide_index=True)


# ══════════════════════════════════════════════════════
# Tab 4: 数据导出
# ══════════════════════════════════════════════════════
with tab_export:
    st.subheader("数据导出")

    ec1, ec2, ec3 = st.columns(3)
    with ec1:
        export_market = st.selectbox("选择市场", ["A", "US"],
                                      format_func=lambda x: "A股" if x == "A" else "美股",
                                      key="export_market")
    with ec2:
        today = _dt_date.today()
        export_start = st.date_input("开始日期", value=today - timedelta(days=7),
                                      key="export_start")
    with ec3:
        export_end = st.date_input("结束日期", value=today, key="export_end")

    export_fmt = st.radio("导出格式", ["CSV", "XLSX"], horizontal=True, key="export_fmt")

    if st.button("📥 导出数据", key="do_export", use_container_width=True):
        start_str = export_start.strftime("%Y-%m-%d")
        end_str = export_end.strftime("%Y-%m-%d")

        if export_fmt == "CSV":
            data = export_cloud_csv(export_market, start_str, end_str)
            if data:
                st.download_button(
                    "⬇️ 下载 CSV", data=data,
                    file_name=f"market_cloud_{export_market}_{start_str}_{end_str}.csv",
                    mime="text/csv",
                )
            else:
                st.warning("所选时间范围内无数据")
        else:
            data = export_cloud_xlsx(export_market, start_str, end_str)
            if data:
                st.download_button(
                    "⬇️ 下载 XLSX", data=data,
                    file_name=f"market_cloud_{export_market}_{start_str}_{end_str}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            else:
                st.warning("所选时间范围内无数据")

    st.divider()
    st.subheader("批量导出 (ZIP)")

    if st.button("📦 生成ZIP包", key="do_zip_export", use_container_width=True):
        start_str = export_start.strftime("%Y-%m-%d")
        end_str = export_end.strftime("%Y-%m-%d")
        fmt = "csv" if export_fmt == "CSV" else "xlsx"

        with st.spinner("正在生成ZIP包..."):
            data = export_cloud_zip(export_market, start_str, end_str, fmt)

        if data:
            st.download_button(
                "⬇️ 下载 ZIP", data=data,
                file_name=f"market_cloud_{export_market}_{start_str}_{end_str}.zip",
                mime="application/zip",
            )
        else:
            st.warning("所选时间范围内无数据")


# ══════════════════════════════════════════════════════
# Tab 5: AI解读
# ══════════════════════════════════════════════════════
with tab_ai:
    st.subheader("🤖 AI行情解读")

    # ── 操作栏 ────────────────────────────────────────
    col1, col2, col3, col4 = st.columns([2, 2, 2, 2])
    with col1:
        report_type = st.selectbox(
            "报告类型",
            ["morning", "evening"],
            format_func=lambda x: "早盘解读" if x == "morning" else "晚盘复盘",
            key="ai_report_type",
        )
    with col2:
        if st.button("🚀 立即生成分析", type="primary", use_container_width=True, key="ai_trigger"):
            with st.spinner(f"正在执行{report_type}AI分析，请稍候..."):
                result = trigger_manual_analysis(report_type)
            if result.get("status") == "success":
                st.success(f"分析完成！报告ID: {result.get('report_id')}")
                st.rerun()
            elif result.get("status") == "skipped":
                st.info(f"跳过: {result.get('reason', '')}")
            else:
                st.error(f"分析失败: {result.get('error', '未知错误')}")
    with col3:
        if st.button("🔄 重新生成", use_container_width=True, key="ai_regenerate"):
            with st.spinner(f"正在重新生成{report_type}AI分析，请稍候..."):
                result = trigger_manual_analysis(report_type)
            if result.get("status") == "success":
                st.success(f"重新生成完成！报告ID: {result.get('report_id')}")
                st.rerun()
            elif result.get("status") == "skipped":
                # 如果是"报告已存在"，则删除后重新生成
                if "报告已存在" in result.get("reason", ""):
                    from web.utils.ai_analyst_service import trigger_regenerate_analysis
                    from datetime import date as _dt_date
                    today = _dt_date.today().strftime("%Y-%m-%d")
                    # 删除旧报告
                    delete_report_by_type_and_date(report_type, today)
                    st.rerun()
                else:
                    st.info(f"跳过: {result.get('reason', '')}")
            else:
                st.error(f"分析失败: {result.get('error', '未知错误')}")
    with col4:
        # Token 消耗统计
        cost = get_cost_summary()
        if cost and cost.get("total_reports", 0) > 0:
            total_cost = cost.get("total_cost_usd", 0) or 0
            total_prompt = cost.get("total_prompt_tokens", 0) or 0
            total_completion = cost.get("total_completion_tokens", 0) or 0
            total_tokens = total_prompt + total_completion
            st.metric("累计Token消耗", f"{total_tokens:,}")
            st.metric("累计成本", f"¥{total_cost * 7:.2f}")  # USD to CNY approx

    st.divider()

    # ── 最新报告展示 ────────────────────────────────────
    st.markdown("### 最新报告")

    latest_morning = get_latest_report("morning")
    latest_evening = get_latest_report("evening")

    if not latest_morning and not latest_evening:
        st.info("暂无AI分析报告，请点击上方按钮生成")
    else:
        # 选择显示哪个报告
        display_options = []
        if latest_morning:
            display_options.append("早盘解读")
        if latest_evening:
            display_options.append("晚盘复盘")

        display_report_type = st.selectbox(
            "选择报告",
            display_options,
            key="ai_display_report",
        )

        report = latest_morning if display_report_type == "早盘解读" else latest_evening
        if report:
            import json

            # 检查报告状态
            if report.get("status") == "failed":
                st.error(f"报告生成失败: {report.get('error_msg', '未知错误')}")
                st.caption(f"报告日期: {report.get('report_date', '')} | "
                           f"Provider: {report.get('llm_provider', '')} | "
                           f"Model: {report.get('llm_model', '')}")
                report = None

        if report:

            def _safe_json(value):
                """安全解析 JSON 字符串，处理空值"""
                if not value or not value.strip():
                    return []
                try:
                    return json.loads(value)
                except (json.JSONDecodeError, TypeError):
                    return []

            # ── 大盘概要 ───────────────────────────────────
            st.markdown("#### 📊 大盘概要")
            st.info(report.get("market_summary", "暂无概要"))

            # ── 热门/冷门板块 ────────────────────────────────
            col1, col2 = st.columns(2)
            with col1:
                st.markdown("#### 🔥 热门板块")
                sector_hot = _safe_json(report.get("sector_hot", "[]"))
                if sector_hot:
                    df_hot = pd.DataFrame(sector_hot)
                    df_hot = df_hot.rename(columns={"sector": "板块", "change_pct": "涨跌幅(%)", "reason": "原因"})
                    st.dataframe(df_hot[["板块", "涨跌幅(%)", "原因"]], use_container_width=True, hide_index=True)
                else:
                    st.info("暂无数据")

            with col2:
                st.markdown("#### ❄️ 冷门板块")
                sector_cold = _safe_json(report.get("sector_cold", "[]"))
                if sector_cold:
                    df_cold = pd.DataFrame(sector_cold)
                    df_cold = df_cold.rename(columns={"sector": "板块", "change_pct": "涨跌幅(%)", "reason": "原因"})
                    st.dataframe(df_cold[["板块", "涨跌幅(%)", "原因"]], use_container_width=True, hide_index=True)
                else:
                    st.info("暂无数据")

            # ── 三源推荐 ─────────────────────────────────
            col1, col2, col3 = st.columns(3)
            with col1:
                st.markdown("#### 🎯 Batch B1推荐")
                batch_b1_recs = _safe_json(report.get("batch_b1_recommendations", "[]"))
                if batch_b1_recs:
                    for rec in batch_b1_recs:
                        with st.expander(f"{rec.get('sector', '')} - {rec.get('reason', '')}"):
                            stocks = rec.get("recommended_stocks", [])
                            if stocks:
                                df_stocks = pd.DataFrame(stocks)
                                df_stocks = df_stocks.rename(columns={
                                    "code": "代码", "name": "名称", "total": "总分",
                                    "grade": "评级", "signal": "信号",
                                    "stop": "止损", "target": "目标", "rr_ratio": "盈亏比"
                                })
                                display_cols = ["代码", "名称", "总分", "评级", "信号", "止损", "目标", "盈亏比"]
                                st.dataframe(df_stocks[display_cols], use_container_width=True, hide_index=True)
                else:
                    st.info("暂无推荐")

            with col2:
                st.markdown("#### 📡 监控池推荐")
                monitor_recs = _safe_json(report.get("monitor_recommendations", "[]"))
                if monitor_recs:
                    for rec in monitor_recs:
                        with st.expander(f"{rec.get('sector', '')} - {rec.get('reason', '')}"):
                            stocks = rec.get("recommended_stocks", [])
                            if stocks:
                                df_stocks = pd.DataFrame(stocks)
                                df_stocks = df_stocks.rename(columns={
                                    "code": "代码", "name": "名称", "total": "总分",
                                    "grade": "评级", "signal": "信号",
                                    "stop": "止损", "target": "目标", "rr_ratio": "盈亏比"
                                })
                                display_cols = ["代码", "名称", "总分", "评级", "信号", "止损", "目标", "盈亏比"]
                                st.dataframe(df_stocks[display_cols], use_container_width=True, hide_index=True)
                else:
                    st.info("暂无推荐")

            with col3:
                st.markdown("#### 🧱 砖型图推荐")
                brick_recs = _safe_json(report.get("brick_recommendations", "[]"))
                if brick_recs:
                    for rec in brick_recs:
                        with st.expander(f"{rec.get('sector', '')} - {rec.get('reason', '')}"):
                            stocks = rec.get("recommended_stocks", [])
                            if stocks:
                                df_stocks = pd.DataFrame(stocks)
                                df_stocks = df_stocks.rename(columns={
                                    "code": "代码", "name": "名称", "total": "总分",
                                    "grade": "评级", "verdict": "判定", "brick_growth": "砖增长"
                                })
                                display_cols = ["代码", "名称", "总分", "评级", "砖增长"]
                                st.dataframe(df_stocks[display_cols], use_container_width=True, hide_index=True)
                else:
                    st.info("暂无推荐")

            # ── 中美股对比 ───────────────────────────────────
            st.markdown("#### 🌏 中美股对比分析")
            st.warning(report.get("cn_us_diff", "暂无分析"))

            # ── 风险提示 ─────────────────────────────────────
            st.markdown("#### ⚠️ 风险提示")
            warnings = _safe_json(report.get("risk_warnings", "[]"))
            if warnings:
                for w in warnings:
                    st.markdown(f"- {w}")
            else:
                st.info("暂无风险提示")

            # ── 操作建议 ─────────────────────────────────────
            st.markdown("#### 📝 操作建议")
            st.success(report.get("action_plan", "暂无建议"))

    st.divider()

    # ── 历史报告 ───────────────────────────────────────────
    st.markdown("### 历史报告")

    reports = list_reports(limit=50)
    if reports:
        # 按类型和日期筛选
        col1, col2 = st.columns(2)
        with col1:
            filter_type = st.selectbox(
                "筛选类型",
                ["全部", "早盘解读", "晚盘复盘"],
                key="ai_history_type",
            )
        with col2:
            filter_status = st.selectbox(
                "筛选状态",
                ["全部", "success", "failed"],
                key="ai_history_status",
            )

        # 应用筛选
        filtered_reports = reports
        if filter_type != "全部":
            report_type_filter = "morning" if filter_type == "早盘解读" else "evening"
            filtered_reports = [r for r in filtered_reports if r["report_type"] == report_type_filter]
        if filter_status != "全部":
            filtered_reports = [r for r in filtered_reports if r["status"] == filter_status]

        if filtered_reports:
            df_history = pd.DataFrame(filtered_reports)
            df_history = df_history.rename(columns={
                "report_type": "类型",
                "report_date": "日期",
                "llm_model": "模型",
                "status": "状态",
                "prompt_tokens": "输入Token",
                "completion_tokens": "输出Token",
                "total_cost_usd": "成本(USD)",
            })
            df_history["类型"] = df_history["类型"].apply(lambda x: "早盘" if x == "morning" else "晚盘")
            df_history = df_history[["日期", "类型", "模型", "状态", "成本(USD)"]]
            st.dataframe(df_history, use_container_width=True, hide_index=True)

            # 报告详情
            if filtered_reports:
                selected_id = st.selectbox(
                    "查看详情",
                    options=[r["id"] for r in filtered_reports],
                    format_func=lambda x: f"#{x} - {next(r['report_date'] for r in filtered_reports if r['id'] == x)}",
                    key="ai_history_detail",
                )

                if selected_id:
                    detail = get_report_detail(selected_id)
                    if detail:
                        with st.expander("报告详情（JSON）", expanded=False):
                            st.json(detail)

                        # 删除按钮
                        col1, col2 = st.columns(2)
                        with col1:
                            if st.button("🗑️ 删除此报告", key=f"delete_{selected_id}"):
                                from web.utils.ai_analyst_service import delete_report
                                if delete_report(selected_id):
                                    st.success("报告已删除")
                                    st.rerun()
                                else:
                                    st.error("删除失败")
                        with col2:
                            report_type = detail.get("report_type")
                            report_date = detail.get("report_date")
                            if st.button("🔄 重新生成此类型", key=f"regen_{selected_id}"):
                                delete_report(selected_id)
                                st.rerun()
        else:
            st.info("没有符合条件的报告")
    else:
        st.info("暂无历史报告")


# ══════════════════════════════════════════════════════
# Tab 6: 设置 — 大盘云图配置
# ══════════════════════════════════════════════════════
with tab_settings:
    st.subheader("大盘云图配置")
    cfg = load_config("market_cloud")

    if cfg:
        # ── 定时调度配置 ──
        st.markdown("**定时调度**")
        sched = cfg.get("schedule", {})

        sc1, sc2, sc3 = st.columns(3)
        with sc1:
            st.markdown("A股午间快照")
            a_mid = sched.get("a_stock_midday", {})
            a_mid_enabled = st.toggle("启用", value=a_mid.get("enabled", True), key="a_mid_enabled")
            a_mid_hour = st.number_input("小时", value=int(a_mid.get("hour", 12)),
                                          min_value=0, max_value=23, key="a_mid_hour")
            a_mid_min = st.number_input("分钟", value=int(a_mid.get("minute", 0)),
                                         min_value=0, max_value=59, key="a_mid_min")

        with sc2:
            st.markdown("A股收盘快照")
            a_close = sched.get("a_stock_close", {})
            a_close_enabled = st.toggle("启用", value=a_close.get("enabled", True), key="a_close_enabled")
            a_close_hour = st.number_input("小时", value=int(a_close.get("hour", 15)),
                                            min_value=0, max_value=23, key="a_close_hour")
            a_close_min = st.number_input("分钟", value=int(a_close.get("minute", 30)),
                                           min_value=0, max_value=59, key="a_close_min")

        with sc3:
            st.markdown("美股快照")
            us = sched.get("us_stock", {})
            us_enabled = st.toggle("启用", value=us.get("enabled", True), key="us_enabled")
            us_hour = st.number_input("小时", value=int(us.get("hour", 6)),
                                       min_value=0, max_value=23, key="us_hour")
            us_min = st.number_input("分钟", value=int(us.get("minute", 0)),
                                      min_value=0, max_value=59, key="us_min")

        # ── 调度器状态显示 ──
        st.markdown("**调度器状态**")
        from web.utils.scheduler_service import get_job_status
        for _jid, _label in [
            ("market_cloud_a_stock_midday", "A股午间"),
            ("market_cloud_a_stock_close", "A股收盘"),
            ("market_cloud_us_stock", "美股"),
        ]:
            _js = get_job_status(_jid)
            if _js:
                st.info(f"{_label}: 已注册 | 下次执行: {_js.get('next_run', '未调度')}")
            else:
                st.warning(f"{_label}: 未注册")

        # ── 抓取参数 ──
        st.markdown("**抓取参数**")
        fetch = cfg.get("fetch", {})
        fc1, fc2, fc3 = st.columns(3)
        with fc1:
            timeout = st.number_input("超时(秒)", value=int(fetch.get("timeout", 30)),
                                       min_value=5, max_value=120)
        with fc2:
            max_retries = st.number_input("最大重试", value=int(fetch.get("max_retries", 3)),
                                           min_value=1, max_value=10)
        with fc3:
            retry_delay = st.number_input("重试间隔(秒)", value=int(fetch.get("retry_delay", 10)),
                                           min_value=1, max_value=60)

        # ── 数据保留 ──
        st.markdown("**数据保留**")
        ret = cfg.get("retention", {})
        retention_days = st.number_input("保留天数", value=int(ret.get("days", 365)),
                                          min_value=7, max_value=3650)

        # ── 保存逻辑 ──
        if st.session_state.pop("_save_market_cloud", False):
            from web.utils.scheduler_service import reload_scheduler
            new_cfg = {
                "sources": cfg.get("sources", {}),
                "schedule": {
                    "a_stock_midday": {
                        "enabled": a_mid_enabled,
                        "hour": a_mid_hour,
                        "minute": a_mid_min,
                        "day_of_week": "mon-fri",
                    },
                    "a_stock_close": {
                        "enabled": a_close_enabled,
                        "hour": a_close_hour,
                        "minute": a_close_min,
                        "day_of_week": "mon-fri",
                    },
                    "us_stock": {
                        "enabled": us_enabled,
                        "hour": us_hour,
                        "minute": us_min,
                        "day_of_week": "mon-fri",
                    },
                },
                "fetch": {
                    "timeout": timeout,
                    "max_retries": max_retries,
                    "retry_delay": retry_delay,
                    "user_agent": fetch.get("user_agent", ""),
                },
                "retention": {"days": retention_days},
            }
            try:
                save_config("market_cloud", new_cfg)
                reload_scheduler()
                st.success("配置已保存并重新加载调度器！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("market_cloud")
    else:
        st.warning("未找到配置文件")

    st.divider()

    # ── AI行情解读配置 ───────────────────────────────────────
    st.subheader("AI行情解读配置")
    st.info("💡 LLM配置（提供商、模型、API Key）已移至「⚙️ 配置管理 → 🤖 LLM配置」页面统一管理")
    ai_cfg = load_config("ai_analyst")

    if ai_cfg:
        # ── 定时调度配置 ──
        st.markdown("**定时调度**")
        ai_sched = ai_cfg.get("schedule", {})

        sc1, sc2 = st.columns(2)
        with sc1:
            st.markdown("早盘解读")
            morn = ai_sched.get("morning_analysis", {})
            morn_enabled = st.toggle("启用", value=morn.get("enabled", True), key="ai_morn_enabled")
            morn_hour = st.number_input("小时", value=int(morn.get("hour", 8)),
                                        min_value=0, max_value=23, key="ai_morn_hour")
            morn_min = st.number_input("分钟", value=int(morn.get("minute", 30)),
                                       min_value=0, max_value=59, key="ai_morn_min")

        with sc2:
            st.markdown("晚盘复盘")
            even = ai_sched.get("evening_analysis", {})
            even_enabled = st.toggle("启用", value=even.get("enabled", True), key="ai_even_enabled")
            even_hour = st.number_input("小时", value=int(even.get("hour", 20)),
                                        min_value=0, max_value=23, key="ai_even_hour")
            even_min = st.number_input("分钟", value=int(even.get("minute", 0)),
                                       min_value=0, max_value=59, key="ai_even_min")

        # ── 调度器状态显示 ──
        st.markdown("**调度器状态**")
        _ai_jobs = [
            ("ai_analyst_morning_analysis", "早盘解读"),
            ("ai_analyst_evening_analysis", "晚盘复盘"),
        ]
        for _jid, _label in _ai_jobs:
            _js = get_job_status(_jid)
            if _js:
                st.info(f"{_label}: 已注册 | 下次执行: {_js.get('next_run', '未调度')}")
            else:
                st.warning(f"{_label}: 未注册")

        # ── 分析参数 ──
        st.markdown("**分析参数**")
        analysis = ai_cfg.get("analysis", {})
        col1, col2, col3 = st.columns(3)
        with col1:
            top_sectors = st.number_input("热门板块数", value=int(analysis.get("top_sectors_count", 10)),
                                          min_value=5, max_value=20, key="ai_top_sectors")
        with col2:
            top_stocks = st.number_input("热门个股数", value=int(analysis.get("top_stocks_count", 20)),
                                         min_value=10, max_value=50, key="ai_top_stocks")
        with col3:
            cloud_days = st.number_input("云图历史天数", value=int(analysis.get("cloud_history_days", 7)),
                                         min_value=3, max_value=30, key="ai_cloud_days")

        st.subheader("候选股筛选阈值")
        col1, col2, col3 = st.columns(3)
        with col1:
            batch_b1_min = st.number_input("📊 Batch B1最低分", value=int(analysis.get("batch_b1_min_score", 85)),
                                           min_value=50, max_value=95, key="ai_batch_b1_min",
                                           help="批量评分入口的PASS候选股最低总分")
        with col2:
            monitor_min = st.number_input("📡 监控池最低分", value=int(analysis.get("monitor_min_score", 70)),
                                          min_value=50, max_value=95, key="ai_monitor_min",
                                          help="监控池PASS/WATCH候选股最低总分")
        with col3:
            brick_min = st.number_input("🧱 砖型图最低分", value=int(analysis.get("brick_min_score", 70)),
                                        min_value=50, max_value=95, key="ai_brick_min",
                                        help="砖型图PASS候选股最低总分")

        # ── 保存逻辑 ──
        if st.session_state.pop("_save_ai_analyst", False):
            from web.utils.scheduler_service import reload_scheduler
            new_cfg = {
                "schedule": {
                    "morning_analysis": {
                        "enabled": morn_enabled,
                        "hour": morn_hour,
                        "minute": morn_min,
                        "day_of_week": "mon-fri",
                    },
                    "evening_analysis": {
                        "enabled": even_enabled,
                        "hour": even_hour,
                        "minute": even_min,
                        "day_of_week": "mon-fri",
                    },
                },
                "analysis": {
                    "top_sectors_count": top_sectors,
                    "top_stocks_count": top_stocks,
                    "week_comparison": analysis.get("week_comparison", True),
                    "batch_b1_min_score": batch_b1_min,
                    "monitor_min_score": monitor_min,
                    "brick_min_score": brick_min,
                    "cloud_history_days": cloud_days,
                },
                "retention": {"days": ai_cfg.get("retention", {}).get("days", 180)},
            }
            try:
                save_config("ai_analyst", new_cfg)
                reload_scheduler()
                st.success("AI配置已保存并重新加载调度器！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("ai_analyst")
    else:
        st.warning("未找到AI配置文件")
