# -*- coding: utf-8 -*-
"""
共享 UI 组件 — 结果表格渲染、下载按钮等
"""
from __future__ import annotations

import json
from io import BytesIO
from typing import Any

import pandas as pd
import streamlit as st


# 判定颜色映射
_VERDICT_COLORS = {
    "PASS": "background-color: #d4edda; color: #155724",
    "WATCH": "background-color: #fff3cd; color: #856404",
    "FAIL": "background-color: #f8d7da; color: #721c24",
}


def render_rating_results_table(results: list[dict[str, Any]]) -> pd.DataFrame:
    """将评分结果转换为 DataFrame 并显示"""
    if not results:
        return pd.DataFrame()

    df = pd.DataFrame(results)

    # 紧止损：非B1信号时显示为空（值为0时替换）
    if "stop_tight" in df.columns:
        df["stop_tight"] = df["stop_tight"].apply(lambda x: "" if x == 0 else x)

    # 显示列映射
    display_map = {
        "rank": "排名", "code": "代码", "name": "名称", "industry": "行业", "close": "收盘价",
        "change_pct": "涨跌幅%", "total_score": "总分",
        "grade": "评级", "verdict": "判定", "signal_type": "信号",
        "trend_class": "趋势", "rr_ratio": "盈亏比",
        "stop": "止损", "stop_tight": "紧止损",
        "comment": "点评",
    }
    existing = {k: v for k, v in display_map.items() if k in df.columns}
    df_display = df[list(existing.keys())].rename(columns=existing)

    return df_display


def render_download_buttons(results: list[dict[str, Any]], prefix: str = "results") -> None:
    """渲染 CSV/JSON 下载按钮"""
    if not results:
        return

    col1, col2 = st.columns(2)
    with col1:
        df = pd.DataFrame(results)
        buf = BytesIO()
        df.to_csv(buf, index=False, encoding="utf-8-sig")
        st.download_button(
            "📥 下载 CSV",
            buf.getvalue(),
            file_name=f"{prefix}.csv",
            mime="text/csv",
        )
    with col2:
        json_str = json.dumps(results, ensure_ascii=False, indent=2)
        st.download_button(
            "📥 下载 JSON",
            json_str.encode("utf-8"),
            file_name=f"{prefix}.json",
            mime="application/json",
        )


def render_verdict_badge(verdict: str) -> str:
    """返回 HTML 格式的判定徽章"""
    style = _VERDICT_COLORS.get(verdict, "")
    return f'<span style="{style}; padding: 2px 8px; border-radius: 4px; font-weight: bold">{verdict}</span>'


# ── 告警级别徽章 ──────────────────────────────────────

_ALERT_COLORS = {
    "orange": "background-color: #FFA500; color: white",
    "yellow": "background-color: #FFD700; color: black",
    "blue":   "background-color: #1E90FF; color: white",
    "purple": "background-color: #9370DB; color: white",
    "grey":   "background-color: #C0C0C0; color: black",
    "none":   "background-color: #808080; color: white",
}
_ALERT_LABELS = {
    "orange": "强信号",
    "yellow": "弱信号",
    "blue":   "熊转牛",
    "purple": "牛转熊",
    "grey":   "白线下行",
    "none":   "无告警",
}


def render_alert_badge(alert_level: str) -> str:
    """返回 HTML 格式的告警级别徽章"""
    style = _ALERT_COLORS.get(alert_level, _ALERT_COLORS["none"])
    label = _ALERT_LABELS.get(alert_level, "无告警")
    return f'<span style="{style}; padding: 2px 8px; border-radius: 4px; font-weight: bold">{label}</span>'


# 纯文本标签映射（用于 st.dataframe 显示）
_ALERT_TEXT_MAP = {
    # 周线定投
    "orange": "🟠 强信号", "yellow": "🟡 弱信号",
    "blue": "📈熊转牛",  "purple": "📉牛转熊",
    "grey": "⚪ 白线下行",
    # 持仓助手
    "urgent": "🔴 止损-清仓",  "warning": "🟡 跌破白线预警",
    "info": "🟢 减仓提醒",
    # 通用
    "none": "⚪ 无告警",
}


def render_alert_text(alert_level: str) -> str:
    """返回纯文本格式的告警级别标签，用于 st.dataframe() 显示"""
    return _ALERT_TEXT_MAP.get(alert_level, "⚪ 无告警")


# ── 标注相关组件 ──────────────────────────────────────

_ANNOTATION_MAP = {1: "✅成功", 0: "❌失败"}


def build_annotated_dataframe(results: list[dict[str, Any]],
                              col_map: dict[str, str]) -> pd.DataFrame:
    """构建带标记列的 DataFrame（标记列在代码列左侧）。

    results 应已包含 LEFT JOIN 带来的 is_successful 字段。
    col_map 为数据库列名→中文显示名的映射。
    """
    if not results:
        return pd.DataFrame()

    df = pd.DataFrame(results)

    # 在代码列左侧插入标记列
    def _map_annotation(val):
        if pd.isna(val) or val is None:
            return "未标记"
        return _ANNOTATION_MAP.get(int(val), "未标记")

    df.insert(0, "标记", df["is_successful"].apply(_map_annotation))

    # 紧止损：值为0时显示为空
    if "stop_tight" in df.columns:
        df["stop_tight"] = df["stop_tight"].apply(
            lambda x: "" if x == 0 or pd.isna(x) else x
        )

    # 保留 col_map 中存在的列 + 标记列
    existing_cols = [c for c in col_map if c in df.columns]
    # 确保标记列在最前
    display_cols = ["标记"] + existing_cols
    df_display = df[display_cols].rename(columns=col_map)
    return df_display


def render_annotation_editor(df_display: pd.DataFrame,
                             run_id: int,
                             db_type: str,
                             key_prefix: str,
                             results_raw: list[dict]) -> None:
    """渲染带行内标记下拉框的 data_editor。

    db_type: "rater" 或 "monitor"
    results_raw: 原始结果列表（用于回查 code）
    """
    from web.utils.db_helper import (
        annotate_stock, clear_rating_annotation,
        annotate_monitor_stock, clear_monitor_annotation,
        annotate_brick_stock, clear_brick_annotation,
    )

    key = f"{key_prefix}_annotation_editor_{run_id}"

    # 记住编辑前的状态用于 on_change 回调
    if key not in st.session_state:
        st.session_state[key] = df_display.copy()

    edited = st.data_editor(
        df_display,
        column_config={
            "标记": st.column_config.SelectboxColumn(
                options=["未标记", "✅成功", "❌失败"],
                required=True,
            ),
        },
        disabled=[c for c in df_display.columns if c != "标记"],
        hide_index=True,
        use_container_width=True,
        key=f"{key}_editor",
    )

    # 检测变更并保存
    prev = st.session_state[key]
    if "标记" in edited.columns and "标记" in prev.columns:
        for i in range(len(edited)):
            new_val = edited.iloc[i]["标记"]
            old_val = prev.iloc[i]["标记"] if i < len(prev) else "未标记"
            if new_val != old_val and i < len(results_raw):
                code = results_raw[i].get("code", "")
                if not code:
                    continue
                if db_type == "rater":
                    if new_val == "✅成功":
                        annotate_stock(run_id, code, is_successful=True)
                    elif new_val == "❌失败":
                        annotate_stock(run_id, code, is_successful=False)
                    elif new_val == "未标记":
                        clear_rating_annotation(run_id, code)
                elif db_type == "brick":
                    if new_val == "✅成功":
                        annotate_brick_stock(run_id, code, is_successful=True)
                    elif new_val == "❌失败":
                        annotate_brick_stock(run_id, code, is_successful=False)
                    elif new_val == "未标记":
                        clear_brick_annotation(run_id, code)
                else:
                    if new_val == "✅成功":
                        annotate_monitor_stock(run_id, code, is_successful=True)
                    elif new_val == "❌失败":
                        annotate_monitor_stock(run_id, code, is_successful=False)
                    elif new_val == "未标记":
                        clear_monitor_annotation(run_id, code)

    # 更新 session state
    st.session_state[key] = edited.copy()


def render_annotation_detail_editor(run_id: int, db_type: str,
                                    results: list[dict],
                                    key_prefix: str) -> None:
    """渲染标注详情编辑器（备注/标签/收益率）。"""
    from web.utils.db_helper import (
        annotate_stock, annotate_monitor_stock, annotate_brick_stock,
    )

    codes = [f"{r.get('code', '')} ({r.get('name', '')})" for r in results]
    if not codes:
        return

    selected_idx = st.selectbox(
        "选择股票编辑标注详情", range(len(codes)),
        format_func=lambda i: codes[i],
        key=f"{key_prefix}_detail_select_{run_id}",
    )

    selected = results[selected_idx]
    code = selected.get("code", "")

    # 当前标记状态
    existing_mark_val = selected.get("is_successful")
    if existing_mark_val is None or (hasattr(existing_mark_val, '__float__') and pd.isna(existing_mark_val)):
        existing_mark = "未标记"
    else:
        existing_mark = _ANNOTATION_MAP.get(int(existing_mark_val), "未标记")

    mark = st.selectbox(
        "标记",
        options=["未标记", "✅成功", "❌失败"],
        index=["未标记", "✅成功", "❌失败"].index(existing_mark),
        key=f"{key_prefix}_mark_{run_id}_{code}",
    )

    existing_notes = selected.get("ann_notes", "") or ""
    existing_tags = selected.get("ann_tags", "") or ""
    existing_return = selected.get("actual_return", None)

    nc1, nc2 = st.columns(2)
    with nc1:
        notes = st.text_input("备注", value=existing_notes,
                              key=f"{key_prefix}_notes_{run_id}_{code}")
    with nc2:
        tags = st.text_input("标签", value=existing_tags,
                             key=f"{key_prefix}_tags_{run_id}_{code}")

    actual_return = st.number_input(
        "实际收益率(%)", value=float(existing_return) if existing_return is not None else 0.0,
        format="%.2f", key=f"{key_prefix}_return_{run_id}_{code}",
    )

    if st.button("保存标注详情", key=f"{key_prefix}_save_detail_{run_id}"):
        # 根据标记下拉框的值设置 is_successful
        mark_val = None
        if mark == "✅成功":
            mark_val = True
        elif mark == "❌失败":
            mark_val = False

        if db_type == "rater":
            annotate_stock(run_id, code, is_successful=mark_val, notes=notes,
                           tags=tags, actual_return=actual_return)
        elif db_type == "brick":
            annotate_brick_stock(run_id, code, is_successful=mark_val,
                                 notes=notes, tags=tags,
                                 actual_return=actual_return)
        else:
            annotate_monitor_stock(run_id, code, is_successful=mark_val,
                                   notes=notes, tags=tags,
                                   actual_return=actual_return)
        st.success(f"已保存 {code} 标注详情")
        st.rerun()


def render_kline_export_buttons(run_id: int, db_type: str) -> None:
    """渲染 K线 ZIP 导出按钮。"""
    from web.utils.db_helper import export_kline_zip

    prefix = {"rater": "run", "monitor": "monitor", "brick": "brick"}.get(db_type, "run")

    ec1, ec2 = st.columns(2)
    with ec1:
        zip_bytes = export_kline_zip(run_id, True, db_type)
        if zip_bytes:
            st.download_button(
                "📥 导出成功标记K线",
                zip_bytes,
                file_name=f"{prefix}_{run_id}_successful_kline.zip",
                mime="application/zip",
            )
        else:
            st.info("暂无成功标记的K线数据")

    with ec2:
        zip_bytes = export_kline_zip(run_id, False, db_type)
        if zip_bytes:
            st.download_button(
                "📥 导出失败标记K线",
                zip_bytes,
                file_name=f"{prefix}_{run_id}_failed_kline.zip",
                mime="application/zip",
            )
        else:
            st.info("暂无失败标记的K线数据")


def render_review_buttons(run_id: int, run_date: str, db_type: str) -> None:
    """渲染一键复盘按钮区域。

    db_type: "rater" 或 "monitor"
    """
    from web.utils.db_helper import batch_review_rating, batch_review_monitor, batch_review_brick

    col1, col2 = st.columns(2)

    with col1:
        if st.button("🔄 三日复盘", key=f"review_3d_{db_type}_{run_id}",
                     use_container_width=True):
            with st.status("正在执行三日复盘...", expanded=True) as status:
                if db_type == "rater":
                    result = batch_review_rating(run_id, run_date, 3)
                elif db_type == "brick":
                    result = batch_review_brick(run_id, run_date, 3)
                else:
                    result = batch_review_monitor(run_id, run_date, 3)

                if "error" in result:
                    st.warning(result["error"])
                    status.update(label="复盘未完成", state="error")
                else:
                    st.write(f"✅ 成功: {result['success']} 只")
                    st.write(f"❌ 失败: {result['fail']} 只")
                    st.write(f"⏭️ 跳过: {result['skipped']} 只")
                    if result.get("errors"):
                        st.write("⚠️ 错误: " + ", ".join(result["errors"]))
                    status.update(label="三日复盘完成", state="complete")
                    st.rerun()

    with col2:
        if st.button("🔄 七日复盘", key=f"review_7d_{db_type}_{run_id}",
                     use_container_width=True):
            with st.status("正在执行七日复盘...", expanded=True) as status:
                if db_type == "rater":
                    result = batch_review_rating(run_id, run_date, 7)
                elif db_type == "brick":
                    result = batch_review_brick(run_id, run_date, 7)
                else:
                    result = batch_review_monitor(run_id, run_date, 7)

                if "error" in result:
                    st.warning(result["error"])
                    status.update(label="复盘未完成", state="error")
                else:
                    st.write(f"✅ 成功: {result['success']} 只")
                    st.write(f"❌ 失败: {result['fail']} 只")
                    st.write(f"⏭️ 跳过: {result['skipped']} 只")
                    if result.get("errors"):
                        st.write("⚠️ 错误: " + ", ".join(result["errors"]))
                    status.update(label="七日复盘完成", state="complete")
                    st.rerun()
