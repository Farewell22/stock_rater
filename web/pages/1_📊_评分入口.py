# -*- coding: utf-8 -*-
"""
评分入口 — B1方法 / 砖型图方法 分组入口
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

from web.utils.rater_service import parse_stock_input, fetch_and_rate, save_run_to_db
from web.utils.brick_rater_service import (
    fetch_and_rate_brick, save_brick_run_to_db,
)
from web.utils.db_helper import (
    # B1
    list_rating_runs, get_rating_run, query_rating_results,
    annotate_stock, get_annotations, rename_run, delete_rating_run,
    get_successful_picks,
    query_rating_results_with_annotations, get_rating_annotation_stats,
    # Brick
    list_brick_runs, get_brick_run,
    query_brick_results, get_all_brick_results,
    annotate_brick_stock, rename_brick_run, delete_brick_run,
    query_brick_results_with_annotations, get_brick_annotation_stats,
    get_brick_kline_by_annotation,
)
from web.utils.ui_components import (
    render_rating_results_table, render_download_buttons,
    build_annotated_dataframe, render_annotation_editor,
    render_annotation_detail_editor, render_kline_export_buttons,
    render_review_buttons,
)
from web.utils.config_manager import (
    load_config, save_config, save_as_default, restore_default,
    has_default, list_backups, restore_from_backup,
)

st.title("📊 评分入口")

# ── 方法选择器 ──────────────────────────────────────────
method = st.radio("选择评分方法", ["B1方法", "砖型图方法"], horizontal=True)


# ══════════════════════════════════════════════════════════════════════════════
# B1 方法（已有功能）
# ══════════════════════════════════════════════════════════════════════════════
if method == "B1方法":

    tab_score, tab_db, tab_settings = st.tabs(["🚀 B1评分", "🗄️ B1评分数据库", "⚙️ 设置"])

    # ── Tab 1: B1 单次评分 ──
    with tab_score:
        st.subheader("单次评分")
        st.caption("输入股票代码进行评分，支持下载结果和保存到数据库")

        c1, c2 = st.columns([3, 1])
        with c1:
            stock_input = st.text_area(
                "输入股票代码（每行一个，支持纯代码或 '代码 名称' 格式）",
                height=150,
                placeholder="000423 东阿阿胶\n000429\n600519 贵州茅台",
            )
        with c2:
            run_name = st.text_input("运行名称（可选）", value="Web单次评分")
            if stock_input.strip():
                parsed = parse_stock_input(stock_input)
                st.metric("识别股票数", len(parsed))
                if parsed:
                    with st.expander("已识别"):
                        for code, name in parsed:
                            st.text(f"{code} {name}")
            else:
                parsed = []

        st.divider()
        if st.button("🚀 开始评分", type="primary", use_container_width=True, disabled=not parsed):
            if not parsed:
                st.warning("请先输入股票代码")
            else:
                codes = [c for c, _ in parsed]
                with st.spinner(f"正在获取K线数据并评分 {len(codes)} 只股票，请稍候..."):
                    try:
                        resp = fetch_and_rate(parsed)
                        results = resp["results"]
                        st.session_state["_rating_results"] = results
                        st.session_state["_rating_kline"] = resp["kline_data"]
                        st.session_state["_rating_stock_list"] = parsed
                        st.success(f"评分完成！共 {len(results)} 只股票")
                    except Exception as e:
                        st.error(f"评分失败: {e}")
                        results = []

        results = st.session_state.get("_rating_results", [])
        if results:
            st.divider()
            st.subheader(f"评分结果 ({len(results)} 只)")

            pass_count = sum(1 for r in results if r.get("verdict") == "PASS")
            watch_count = sum(1 for r in results if r.get("verdict") == "WATCH")
            fail_count = sum(1 for r in results if r.get("verdict") == "FAIL")

            sc1, sc2, sc3 = st.columns(3)
            sc1.metric("PASS", pass_count)
            sc2.metric("WATCH", watch_count)
            sc3.metric("FAIL", fail_count)

            df = render_rating_results_table(results)
            if not df.empty:
                st.dataframe(df, use_container_width=True, hide_index=True)

            render_download_buttons(results, prefix=f"rating_{len(results)}stocks")

            if st.button("💾 保存到数据库", use_container_width=True):
                try:
                    stock_list = st.session_state.get("_rating_stock_list", [])
                    kline_data = st.session_state.get("_rating_kline")
                    run_id = save_run_to_db(results, run_name, stock_list,
                                            kline_data=kline_data)
                    st.success(f"已保存到数据库，运行ID: {run_id}")
                except Exception as e:
                    st.error(f"保存失败: {e}")

    # ── Tab 2: B1 评分数据库 ──
    with tab_db:
        st.subheader("评分数据库")
        st.caption("查看历史评分运行记录")

        runs = list_rating_runs(limit=100)
        if not runs:
            st.info("暂无评分运行记录")
        else:
            df_runs = pd.DataFrame(runs)
            run_options = {f"#{r['id']} — {r.get('name', '') or r.get('run_date', '')} ({r.get('stock_count', 0)}只)": r["id"]
                           for r in runs}
            selected_label = st.selectbox("选择运行记录", list(run_options.keys()))
            run_id = run_options[selected_label]

            run_info = get_rating_run(run_id)
            if run_info:
                c1, c2, c3, c4 = st.columns(4)
                with c1:
                    st.metric("运行ID", run_info["id"])
                with c2:
                    st.metric("日期", f"{run_info.get('run_date', '')} {run_info.get('run_time', '')}")
                with c3:
                    st.metric("股票数", run_info.get("stock_count", 0))
                with c4:
                    summary = run_info.get("summary_json", {})
                    st.metric("PASS/FAIL", f"{summary.get('pass_count', '?')}/{summary.get('fail_count', '?')}")

                try:
                    stats = get_rating_annotation_stats(run_id)
                    sc1, sc2, sc3 = st.columns(3)
                    sc1.metric("✅ 成功", stats.get("success", 0))
                    sc2.metric("❌ 失败", stats.get("fail", 0))
                    sc3.metric("未标记", stats.get("unmarked", 0))
                except Exception:
                    pass

                st.divider()
                ac1, ac2 = st.columns(2)
                with ac1:
                    new_name = st.text_input("重命名", value=run_info.get("name", ""), key="rename_input")
                    if st.button("📝 重命名", use_container_width=True):
                        rename_run(run_id, new_name)
                        st.success("已重命名")
                        st.rerun()
                with ac2:
                    if st.button("🗑️ 删除运行", use_container_width=True, type="secondary"):
                        delete_rating_run(run_id)
                        st.success("已删除")
                        st.rerun()

                st.divider()
                st.subheader("一键复盘")
                render_review_buttons(run_id, run_info["run_date"], "rater")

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

                results = query_rating_results_with_annotations(run_id, **kwargs)

                if results:
                    col_map = {
                        "code": "代码", "name": "名称", "industry": "行业",
                        "close_price": "收盘价", "change_pct": "涨跌幅(%)",
                        "total": "总分", "grade": "等级",
                        "verdict": "判定", "signal_type": "信号",
                        "rr_ratio": "盈亏比",
                        "stop_price": "止损", "stop_tight": "紧止损",
                        "return_3d": "三日收益率(%)", "return_7d": "七日收益率(%)",
                        "comment": "评语",
                    }

                    df_display = build_annotated_dataframe(results, col_map)
                    render_annotation_editor(df_display, run_id, "rater", "rating", results)

                    st.divider()
                    ec1, ec2, ec3, ec4 = st.columns(4)
                    with ec1:
                        csv_buf = BytesIO()
                        df_export = pd.DataFrame(results)
                        export_cols = [c for c in col_map if c in df_export.columns]
                        df_export = df_export[export_cols].rename(columns=col_map)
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
                                           file_name=f"run_{run_id}_results.csv", mime="text/csv")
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
                                           file_name=f"run_{run_id}_results.json", mime="application/json")
                    with ec3:
                        pass
                    with ec4:
                        pass

                    st.divider()
                    st.subheader("K线数据导出")
                    render_kline_export_buttons(run_id, "rater")

                    st.divider()
                    st.subheader("标注详情")
                    render_annotation_detail_editor(run_id, "rater", results, "rating")
                else:
                    st.info("无匹配结果")

    # ── Tab 3: B1 设置 ──
    with tab_settings:
        st.subheader("评分引擎配置 (stock_rater.yaml)")

        def _render_action_buttons(name: str):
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

        cfg = load_config("stock_rater")

        if cfg:
            st.markdown("#### 九维度权重（总和需为 1.0）")
            weights_cfg = cfg.get("weights", {})
            wa1, wa2, wa3, wa4, wa5 = st.columns(5)
            with wa1:
                trend = st.number_input("趋势结构", value=float(weights_cfg.get("trend", 0.05)),
                                        min_value=0.0, max_value=1.0, step=0.05, key="w_trend",
                                        help="日线趋势（MA排列、斜率）。上涨中回调不重罚")
                weekly_trend = st.number_input("周线趋势", value=float(weights_cfg.get("weekly_trend", 0.05)),
                                               min_value=0.0, max_value=1.0, step=0.05, key="w_weekly_trend",
                                               help="周线趋势分类分（多头控盘=90/震荡=55/逆势=25）")
            with wa2:
                position = st.number_input("价格位置", value=float(weights_cfg.get("position", 0.05)),
                                           min_value=0.0, max_value=1.0, step=0.05, key="w_position",
                                           help="相对区间高低点的位置百分比")
                volume = st.number_input("量价行为", value=float(weights_cfg.get("volume", 0.05)),
                                         min_value=0.0, max_value=1.0, step=0.05, key="w_volume",
                                         help="涨跌量比、最大量K线方向。上涨中缩量是利好")
            with wa3:
                abnormal = st.number_input("前期异动", value=float(weights_cfg.get("abnormal", 0.05)),
                                           min_value=0.0, max_value=1.0, step=0.05, key="w_abnormal",
                                           help="主力建仓痕迹、异常放量天数")
                n_type_pullback = st.number_input("N型回调到位", value=float(weights_cfg.get("n_type_pullback", 0.45)),
                                                  min_value=0.0, max_value=1.0, step=0.05, key="w_n_type",
                                                  help="核心维度：上涨N型回调到位评分")
            with wa4:
                chart_perfection = st.number_input("图形完美度", value=float(weights_cfg.get("chart_perfection", 0.15)),
                                                   min_value=0.0, max_value=1.0, step=0.05, key="w_chart",
                                                   help="回调平滑度、一致缩量、清晰支撑位")
                risk_reward = st.number_input("盈亏比", value=float(weights_cfg.get("risk_reward", 0.10)),
                                              min_value=0.0, max_value=1.0, step=0.05, key="w_rr",
                                              help="风险收益比评分（封顶5:1）")
            with wa5:
                kdj = st.number_input("KDJ", value=float(weights_cfg.get("kdj", 0.05)),
                                      min_value=0.0, max_value=1.0, step=0.05, key="w_kdj",
                                      help="KDJ评分维度：J值水平（绝对+历史分位）与拐头趋势")

            weight_sum = trend + weekly_trend + position + volume + abnormal + n_type_pullback + chart_perfection + risk_reward + kdj
            if abs(weight_sum - 1.0) > 0.001:
                st.warning(f"⚠️ 权重总和 = {weight_sum:.2f}，应为 1.0")
            else:
                st.info(f"权重总和 = {weight_sum:.2f} ✓")

            st.markdown("#### N型回调参数")
            ntype_cfg = cfg.get("n_type", {})
            n1, n2, n3, n4, n5 = st.columns(5)
            with n1:
                swing_window = st.number_input("波段检测窗口", value=int(ntype_cfg.get("swing_window", 3)),
                                               min_value=1, max_value=10)
            with n2:
                pullback_min = st.number_input("回调下限%", value=float(ntype_cfg.get("pullback_ideal_min", 10.0)),
                                               min_value=0.0, step=1.0)
            with n3:
                pullback_max = st.number_input("回调上限%", value=float(ntype_cfg.get("pullback_ideal_max", 25.0)),
                                               min_value=0.0, step=1.0)
            with n4:
                ground_vol_ratio = st.number_input("地量比率", value=float(ntype_cfg.get("ground_vol_ratio", 0.6)),
                                                   min_value=0.0, max_value=1.0, step=0.1)
            with n5:
                ground_vol_period = st.number_input("地量回溯天数", value=int(ntype_cfg.get("ground_vol_period", 30)),
                                                    min_value=5, max_value=90)

            st.markdown("#### 判定阈值")
            thresholds_cfg = cfg.get("thresholds", {})
            t1, t2 = st.columns(2)
            with t1:
                pass_score = st.number_input("PASS 阈值", value=int(thresholds_cfg.get("pass", 75)),
                                             min_value=0, max_value=100)
            with t2:
                watch_score = st.number_input("WATCH 阈值", value=int(thresholds_cfg.get("watch", 60)),
                                              min_value=0, max_value=100)

            st.markdown("#### 强制 FAIL 条件")
            ff_cfg = cfg.get("force_fail", {})
            f1, f2, f3 = st.columns(3)
            with f1:
                vol_below = st.number_input("量价行为低于", value=int(ff_cfg.get("volume_below", 30)),
                                            min_value=0, max_value=100)
            with f2:
                abn_below = st.number_input("前期异动低于", value=int(ff_cfg.get("abnormal_below", 25)),
                                            min_value=0, max_value=100)
            with f3:
                descending_n_type = st.checkbox("过滤下跌N型", value=bool(ff_cfg.get("descending_n_type", True)))

            st.markdown("#### 周线分析")
            weekly_cfg = cfg.get("weekly", {})
            weekly_enabled = st.checkbox("启用周线分析", value=bool(weekly_cfg.get("enabled", True)))
            ma_periods = st.text_input("MA 周期（逗号分隔）",
                                       value=",".join(str(x) for x in weekly_cfg.get("ma_periods", [5, 10, 20])))

            st.markdown("#### 信号识别参数")
            sig_cfg = cfg.get("signal", {})
            s1, s2 = st.columns(2)
            with s1:
                b2_change = st.number_input("B2最小涨幅%", value=float(sig_cfg.get("b2_min_change_pct", 4.0)),
                                            min_value=0.0, step=0.5)
                b2_vol = st.number_input("B2最小量比", value=float(sig_cfg.get("b2_min_vol_ratio", 1.5)),
                                         min_value=0.0, step=0.1)
            with s2:
                b1_vol = st.number_input("B1缩量量比上限", value=float(sig_cfg.get("b1_max_vol_ratio", 0.8)),
                                         min_value=0.0, step=0.1)
                b1_pos = st.number_input("B1最大位置%", value=int(sig_cfg.get("b1_max_position", 65)),
                                         min_value=0, max_value=100)
            abn_vol_th = st.number_input("异常放量阈值（倍数）",
                                         value=float(sig_cfg.get("abnormal_vol_threshold", 2.0)),
                                         min_value=0.0, step=0.1)

            if st.session_state.pop(f"_save_stock_rater", False):
                new_cfg = {
                    "weights": {
                        "trend": trend, "weekly_trend": weekly_trend,
                        "position": position, "volume": volume, "abnormal": abnormal,
                        "n_type_pullback": n_type_pullback, "chart_perfection": chart_perfection,
                        "risk_reward": risk_reward, "kdj": kdj,
                    },
                    "thresholds": {"pass": pass_score, "watch": watch_score},
                    "force_fail": {
                        "volume_below": vol_below, "abnormal_below": abn_below,
                        "descending_n_type": descending_n_type,
                    },
                    "weekly": {"enabled": weekly_enabled,
                               "ma_periods": [int(x.strip()) for x in ma_periods.split(",") if x.strip()]},
                    "signal": {"b2_min_change_pct": b2_change, "b2_min_vol_ratio": b2_vol,
                               "b1_max_vol_ratio": b1_vol, "b1_max_position": b1_pos,
                               "abnormal_vol_threshold": abn_vol_th},
                    "n_type": {
                        "swing_window": swing_window,
                        "pullback_ideal_min": pullback_min, "pullback_ideal_max": pullback_max,
                        "ground_vol_ratio": ground_vol_ratio, "ground_vol_period": ground_vol_period,
                    },
                }
                try:
                    save_config("stock_rater", new_cfg)
                    st.success("配置已保存！")
                except Exception as e:
                    st.error(f"保存失败: {e}")

            _render_action_buttons("stock_rater")
        else:
            st.warning("未找到配置文件")


# ══════════════════════════════════════════════════════════════════════════════
# 砖型图方法（新增）
# ══════════════════════════════════════════════════════════════════════════════
else:

    tab_brick_score, tab_brick_db, tab_brick_settings = st.tabs([
        "🧱 砖型图评分", "🗄️ 砖型图评分数据库", "⚙️ 砖型图指标设置",
    ])

    # ── Tab 1: 砖型图评分 ──
    with tab_brick_score:
        st.subheader("砖型图评分")
        st.caption("使用砖型图（Brick Chart）指标对股票进行评分，支持积极/保守两种模式")

        c1, c2 = st.columns([3, 1])
        with c1:
            brick_stock_input = st.text_area(
                "输入股票代码（每行一个，支持纯代码或 '代码 名称' 格式）",
                height=150,
                placeholder="000423 东阿阿胶\n000429\n600519 贵州茅台",
                key="brick_input",
            )
        with c2:
            brick_run_name = st.text_input("运行名称（可选）", value="砖型图评分", key="brick_run_name")
            brick_mode = st.radio("评分模式", ["积极模式", "保守模式"], horizontal=True,
                                  help="积极模式=直接评分排序；保守模式=八道关卡筛选")
            mode_map = {"积极模式": "aggressive", "保守模式": "conservative"}

            if brick_stock_input.strip():
                brick_parsed = parse_stock_input(brick_stock_input)
                st.metric("识别股票数", len(brick_parsed))
                if brick_parsed:
                    with st.expander("已识别"):
                        for code, name in brick_parsed:
                            st.text(f"{code} {name}")
            else:
                brick_parsed = []

        st.divider()
        if st.button("🧱 开始砖型图评分", type="primary", use_container_width=True,
                     disabled=not brick_parsed, key="brick_start"):
            if not brick_parsed:
                st.warning("请先输入股票代码")
            else:
                with st.spinner(f"正在获取K线数据并进行砖型图评分 {len(brick_parsed)} 只股票..."):
                    try:
                        resp = fetch_and_rate_brick(brick_parsed, mode=mode_map[brick_mode])
                        brick_results = resp["results"]
                        st.session_state["_brick_results"] = brick_results
                        st.session_state["_brick_kline"] = resp["kline_data"]
                        st.session_state["_brick_stock_list"] = brick_parsed
                        st.success(f"砖型图评分完成！共 {len(brick_results)} 只股票")
                    except Exception as e:
                        st.error(f"评分失败: {e}")
                        brick_results = []

        brick_results = st.session_state.get("_brick_results", [])
        if brick_results:
            st.divider()
            st.subheader(f"砖型图评分结果 ({len(brick_results)} 只)")

            pass_count = sum(1 for r in brick_results if r.get("verdict") == "PASS")
            watch_count = sum(1 for r in brick_results if r.get("verdict") == "WATCH")
            fail_count = sum(1 for r in brick_results if r.get("verdict") == "FAIL")

            sc1, sc2, sc3 = st.columns(3)
            sc1.metric("PASS", pass_count)
            sc2.metric("WATCH", watch_count)
            sc3.metric("FAIL", fail_count)

            # 展示砖型图结果表格
            if brick_results:
                df_brick = pd.DataFrame(brick_results)
                brick_col_map = {
                    "rank": "排名", "code": "代码", "name": "名称", "industry": "行业",
                    "brick_growth": "砖增长倍数", "brick_latest": "最新红柱",
                    "green_run": "连续绿柱", "checks_passed": "通过关卡",
                    "score_kline": "K线形态分", "upper_shadow_ratio": "上影线比例",
                    "total": "总分", "grade": "等级", "verdict": "判定",
                    "change_pct": "涨跌幅%", "comment": "评语",
                }
                existing = {k: v for k, v in brick_col_map.items() if k in df_brick.columns}
                df_display = df_brick[list(existing.keys())].rename(columns=existing)

                # 关卡列特殊处理
                if "checks_total" in df_brick.columns:
                    df_display["通过关卡"] = df_display["通过关卡"].astype(str) + "/" + df_brick["checks_total"].astype(str)

                st.dataframe(df_display, use_container_width=True, hide_index=True)

            render_download_buttons(brick_results, prefix=f"brick_rating_{len(brick_results)}stocks")

            if st.button("💾 保存砖型图评分到数据库", use_container_width=True, key="save_brick"):
                try:
                    stock_list = st.session_state.get("_brick_stock_list", [])
                    kline_data = st.session_state.get("_brick_kline")
                    run_id = save_brick_run_to_db(
                        brick_results, brick_run_name, stock_list,
                        mode=mode_map[brick_mode], kline_data=kline_data,
                    )
                    st.success(f"已保存到砖型图数据库，运行ID: {run_id}")
                except Exception as e:
                    st.error(f"保存失败: {e}")

    # ── Tab 2: 砖型图评分数据库 ──
    with tab_brick_db:
        st.subheader("砖型图评分数据库")
        st.caption("查看历史砖型图评分运行记录")

        brick_runs = list_brick_runs(limit=100)
        if not brick_runs:
            st.info("暂无砖型图评分运行记录")
        else:
            run_options = {f"#{r['id']} — {r.get('name', '') or r.get('run_date', '')} "
                          f"(mode: {r.get('mode', '?')}, {r.get('stock_count', 0)}只)": r["id"]
                          for r in brick_runs}
            selected_label = st.selectbox("选择运行记录", list(run_options.keys()),
                                          key="brick_run_select")
            run_id = run_options[selected_label]

            run_info = get_brick_run(run_id)
            if run_info:
                c1, c2, c3, c4 = st.columns(4)
                with c1:
                    st.metric("运行ID", run_info["id"])
                with c2:
                    st.metric("日期", f"{run_info.get('run_date', '')} {run_info.get('run_time', '')}")
                with c3:
                    st.metric("股票数", run_info.get("stock_count", 0))
                with c4:
                    summary = run_info.get("summary_json", {})
                    st.metric("PASS/FAIL", f"{summary.get('pass_count', '?')}/{summary.get('fail_count', '?')}")
                st.caption(f"评分模式: {run_info.get('mode', 'aggressive')}")

                try:
                    stats = get_brick_annotation_stats(run_id)
                    sc1, sc2, sc3 = st.columns(3)
                    sc1.metric("✅ 成功", stats.get("success", 0))
                    sc2.metric("❌ 失败", stats.get("fail", 0))
                    sc3.metric("未标记", stats.get("unmarked", 0))
                except Exception:
                    pass

                st.divider()
                ac1, ac2 = st.columns(2)
                with ac1:
                    new_name = st.text_input("重命名", value=run_info.get("name", ""),
                                             key="brick_rename_input")
                    if st.button("📝 重命名", use_container_width=True, key="brick_rename"):
                        rename_brick_run(run_id, new_name)
                        st.success("已重命名")
                        st.rerun()
                with ac2:
                    if st.button("🗑️ 删除运行", use_container_width=True, type="secondary",
                                 key="brick_delete"):
                        delete_brick_run(run_id)
                        st.success("已删除")
                        st.rerun()

                st.divider()
                st.subheader("一键复盘")
                render_review_buttons(run_id, run_info["run_date"], "brick")

                st.divider()
                f1, f2, f3 = st.columns(3)
                with f1:
                    verdict_filter = st.multiselect("判定", ["PASS", "WATCH", "FAIL"], default=[],
                                                    key="brick_vf")
                with f2:
                    min_total = st.slider("最低总分", 0, 100, 0, key="brick_min_total")
                with f3:
                    annotation_filter = st.selectbox("标记", ["全部", "✅成功", "❌失败", "未标记"],
                                                     key="brick_af")

                kwargs = {}
                if verdict_filter:
                    kwargs["verdict"] = verdict_filter
                if min_total > 0:
                    kwargs["min_total"] = min_total
                if annotation_filter != "全部":
                    kwargs["annotation_status"] = (
                        "success" if annotation_filter == "✅成功"
                        else "fail" if annotation_filter == "❌失败"
                        else "unmarked"
                    )

                brick_db_results = query_brick_results_with_annotations(run_id, **kwargs)

                if brick_db_results:
                    col_map = {
                        "code": "代码", "name": "名称", "industry": "行业",
                        "brick_growth": "砖增长", "green_run": "连绿",
                        "score_kline": "K线形态分", "upper_shadow_ratio": "上影线比例",
                        "total": "总分", "grade": "等级",
                        "verdict": "判定", "change_pct": "涨跌幅(%)",
                        "comment": "评语",
                    }
                    df_display = build_annotated_dataframe(brick_db_results, col_map)
                    render_annotation_editor(df_display, run_id, "brick", "brick_rating", brick_db_results)

                    # 导出
                    st.divider()
                    ec1, ec2, ec3 = st.columns(3)
                    with ec1:
                        csv_buf = BytesIO()
                        df_export = pd.DataFrame(brick_db_results)
                        export_cols = [c for c in col_map if c in df_export.columns]
                        df_export = df_export[export_cols].rename(columns=col_map)
                        _ANNOTATION_MAP = {1: "✅成功", 0: "❌失败"}
                        df_export.insert(0, "标记", pd.Series(brick_db_results).apply(
                            lambda r: _ANNOTATION_MAP.get(int(r["is_successful"]), "未标记")
                            if r.get("is_successful") is not None and not pd.isna(r.get("is_successful"))
                            else "未标记"
                        ))
                        df_export["备注"] = [r.get("ann_notes", "") or "" for r in brick_db_results]
                        df_export["实际收益率(%)"] = [r.get("actual_return", None) for r in brick_db_results]
                        df_export.to_csv(csv_buf, index=False, encoding="utf-8-sig")
                        st.download_button("📥 下载 CSV", csv_buf.getvalue(),
                                           file_name=f"brick_run_{run_id}_results.csv", mime="text/csv")
                    with ec2:
                        json_buf = BytesIO()
                        export_results = []
                        for r in brick_db_results:
                            er = {col_map.get(k, k): v for k, v in r.items() if k in col_map}
                            ann_val = r.get("is_successful")
                            er["标记"] = _ANNOTATION_MAP.get(int(ann_val), "未标记") if ann_val is not None and not pd.isna(ann_val) else "未标记"
                            er["备注"] = r.get("ann_notes", "") or ""
                            er["实际收益率(%)"] = r.get("actual_return", None)
                            export_results.append(er)
                        json_buf.write(json.dumps(export_results, ensure_ascii=False, indent=2).encode("utf-8"))
                        st.download_button("📥 下载 JSON", json_buf.getvalue(),
                                           file_name=f"brick_run_{run_id}_results.json", mime="application/json")
                    with ec3:
                        pass

                    # K线导出
                    st.divider()
                    st.subheader("K线数据导出")
                    render_kline_export_buttons(run_id, "brick")

                    # 标注详情
                    st.divider()
                    st.subheader("标注详情")
                    render_annotation_detail_editor(run_id, "brick", brick_db_results, "brick_rating")
                else:
                    st.info("无匹配结果")

    # ── Tab 3: 砖型图设置 ──
    with tab_brick_settings:
        st.subheader("砖型图指标设置 (brick_rater.yaml)")

        def _render_brick_action_buttons(name: str):
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                if st.button("💾 保存配置", key=f"save_{name}", use_container_width=True):
                    st.session_state[f"_save_{name}"] = True
            with col2:
                if st.button("📌 保存为默认", key=f"default_{name}", use_container_width=True):
                    try:
                        save_as_default(name)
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

        brick_cfg = load_config("brick_rater")

        if brick_cfg:
            # 砖型图计算参数
            st.markdown("#### 砖型图计算参数")
            b_cfg = brick_cfg.get("brick", {})
            bc1, bc2, bc3, bc4, bc5 = st.columns(5)
            with bc1:
                b_n = st.number_input("n(HHV窗口)", value=int(b_cfg.get("n", 4)),
                                      min_value=2, max_value=20, key="b_n")
                b_m1 = st.number_input("m1(空方平滑)", value=int(b_cfg.get("m1", 4)),
                                       min_value=2, max_value=20, key="b_m1")
            with bc2:
                b_m2 = st.number_input("m2(多方一阶)", value=int(b_cfg.get("m2", 6)),
                                       min_value=2, max_value=20, key="b_m2")
                b_m3 = st.number_input("m3(多方二阶)", value=int(b_cfg.get("m3", 6)),
                                       min_value=2, max_value=20, key="b_m3")
            with bc3:
                b_t = st.number_input("t(裁剪阈值)", value=float(b_cfg.get("t", 4.0)),
                                      min_value=0.0, max_value=20.0, step=0.5, key="b_t")
                b_shift1 = st.number_input("shift1", value=float(b_cfg.get("shift1", 90.0)),
                                           min_value=0.0, max_value=200.0, step=1.0, key="b_shift1")
            with bc4:
                b_shift2 = st.number_input("shift2", value=float(b_cfg.get("shift2", 100.0)),
                                           min_value=0.0, max_value=200.0, step=1.0, key="b_shift2")

            # 评分模式
            st.markdown("#### 评分模式")
            brick_mode_setting = st.selectbox(
                "默认评分模式", ["aggressive", "conservative"],
                index=0 if brick_cfg.get("mode", "aggressive") == "aggressive" else 1,
                key="b_mode",
            )

            # 选股条件参数（保守模式）
            st.markdown("#### 选股条件参数（保守模式）")
            p_cfg = brick_cfg.get("preselect", {})
            pc1, pc2, pc3 = st.columns(3)
            with pc1:
                b_daily_ret = st.number_input("今日涨幅上限",
                                              value=float(p_cfg.get("daily_return_threshold", 0.20)),
                                              min_value=0.0, max_value=1.0, step=0.01, key="b_daily_ret",
                                              help="涨幅超过此值的股票被过滤")
            with pc2:
                b_growth_ratio = st.number_input("红柱/绿柱最小比率",
                                                 value=float(p_cfg.get("brick_growth_ratio", 0.5)),
                                                 min_value=0.0, max_value=5.0, step=0.1, key="b_growth_ratio",
                                                 help="今日红柱 >= 此值 × |昨日绿柱|")
            with pc3:
                b_min_green = st.number_input("最少连续绿柱数",
                                              value=int(p_cfg.get("min_prior_green_bars", 1)),
                                              min_value=0, max_value=10, key="b_min_green")

            # 知行线参数
            st.markdown("#### 知行线参数")
            z_cfg = brick_cfg.get("zxdq", {})
            zc1, zc2, zc3, zc4 = st.columns(4)
            with zc1:
                b_zxdq_ratio = st.number_input("zxdq比率",
                                               value=float(z_cfg.get("zxdq_ratio", 1.47)),
                                               min_value=0.0, max_value=5.0, step=0.01, key="b_zxdq_ratio",
                                               help="close < zxdq × 此值")
            with zc2:
                b_zxdq_span = st.number_input("zxdq span", value=int(z_cfg.get("zxdq_span", 10)),
                                              min_value=2, max_value=30, key="b_zxdq_span")
            with zc3:
                b_require_zxdq_gt = st.checkbox("要求zxdq>zxdkx",
                                                value=bool(z_cfg.get("require_zxdq_gt_zxdkx", True)),
                                                key="b_zxdq_gt")

            # 周线参数
            st.markdown("#### 周线参数")
            w_cfg = brick_cfg.get("weekly", {})
            wc1, wc2, wc3 = st.columns(3)
            with wc1:
                b_require_weekly = st.checkbox("要求周线多头",
                                               value=bool(w_cfg.get("require_weekly_ma_bull", True)),
                                               key="b_weekly")
            with wc2:
                b_ma_short = st.number_input("短期MA", value=int(w_cfg.get("ma_short", 5)),
                                             min_value=3, max_value=30, key="b_ma_short")
            with wc3:
                b_ma_long = st.number_input("长期MA", value=int(w_cfg.get("ma_long", 20)),
                                            min_value=10, max_value=60, key="b_ma_long")

            # K线形态参数
            st.markdown("#### K线形态参数")
            kline_cfg = brick_cfg.get("kline_pattern", {})
            kc1, kc2 = st.columns(2)
            with kc1:
                b_shadow_fail = st.number_input("上影线 FAIL 阈值",
                                                value=float(kline_cfg.get("shadow_fail_threshold", 2.0)),
                                                min_value=0.5, max_value=10.0, step=0.1, key="b_shadow_fail",
                                                help="上影线/实体 >= 此值，直接判 FAIL")
            with kc2:
                b_shadow_warn = st.number_input("上影线 WARN 阈值",
                                                value=float(kline_cfg.get("shadow_warn_threshold", 1.0)),
                                                min_value=0.3, max_value=5.0, step=0.1, key="b_shadow_warn",
                                                help="上影线/实体 >= 此值，低分警告")

            # 评分权重
            st.markdown("#### 评分权重（总和需为 1.0）")
            wgt_cfg = brick_cfg.get("weights", {})
            wg1, wg2, wg3, wg4, wg5, wg6 = st.columns(6)
            with wg1:
                w_growth = st.number_input("砖增长", value=float(wgt_cfg.get("brick_growth", 0.35)),
                                           min_value=0.0, max_value=1.0, step=0.05, key="w_b_growth")
            with wg2:
                w_height = st.number_input("红柱高度", value=float(wgt_cfg.get("brick_height", 0.15)),
                                           min_value=0.0, max_value=1.0, step=0.05, key="w_b_height")
            with wg3:
                w_gr = st.number_input("连续绿柱", value=float(wgt_cfg.get("green_run", 0.12)),
                                       min_value=0.0, max_value=1.0, step=0.05, key="w_b_gr")
            with wg4:
                w_zxdq = st.number_input("ZXDQ位置", value=float(wgt_cfg.get("zxdq_position", 0.08)),
                                         min_value=0.0, max_value=1.0, step=0.05, key="w_b_zxdq")
            with wg5:
                w_weekly = st.number_input("周线状态", value=float(wgt_cfg.get("weekly_trend", 0.12)),
                                           min_value=0.0, max_value=1.0, step=0.05, key="w_b_weekly")
            with wg6:
                w_kline = st.number_input("K线形态", value=float(wgt_cfg.get("kline_pattern", 0.18)),
                                          min_value=0.0, max_value=1.0, step=0.05, key="w_b_kline")

            weight_sum = w_growth + w_height + w_gr + w_zxdq + w_weekly + w_kline
            if abs(weight_sum - 1.0) > 0.001:
                st.warning(f"⚠️ 权重总和 = {weight_sum:.2f}，应为 1.0")
            else:
                st.info(f"权重总和 = {weight_sum:.2f} ✓")

            # 阈值
            st.markdown("#### 判定阈值")
            th_cfg = brick_cfg.get("thresholds", {})
            th1, th2 = st.columns(2)
            with th1:
                th_pass = st.number_input("PASS 阈值", value=int(th_cfg.get("pass", 75)),
                                          min_value=0, max_value=100, key="b_th_pass")
            with th2:
                th_watch = st.number_input("WATCH 阈值", value=int(th_cfg.get("watch", 60)),
                                           min_value=0, max_value=100, key="b_th_watch")

            # 保存
            if st.session_state.pop(f"_save_brick_rater", False):
                new_cfg = {
                    "brick": {
                        "n": b_n, "m1": b_m1, "m2": b_m2, "m3": b_m3,
                        "t": b_t, "shift1": b_shift1, "shift2": b_shift2,
                        "sma_w1": 1, "sma_w2": 1, "sma_w3": 1,
                    },
                    "mode": brick_mode_setting,
                    "preselect": {
                        "daily_return_threshold": b_daily_ret,
                        "brick_growth_ratio": b_growth_ratio,
                        "min_prior_green_bars": b_min_green,
                    },
                    "zxdq": {
                        "zxdq_ratio": b_zxdq_ratio,
                        "zxdq_span": b_zxdq_span,
                        "require_zxdq_gt_zxdkx": b_require_zxdq_gt,
                        "m1": 14, "m2": 28, "m3": 57, "m4": 114,
                    },
                    "weekly": {
                        "require_weekly_ma_bull": b_require_weekly,
                        "ma_short": b_ma_short, "ma_mid": 10, "ma_long": b_ma_long,
                    },
                    "kline_pattern": {
                        "shadow_fail_threshold": b_shadow_fail,
                        "shadow_warn_threshold": b_shadow_warn,
                    },
                    "weights": {
                        "brick_growth": w_growth, "brick_height": w_height,
                        "green_run": w_gr, "zxdq_position": w_zxdq,
                        "weekly_trend": w_weekly, "kline_pattern": w_kline,
                    },
                    "thresholds": {"pass": th_pass, "watch": th_watch},
                }
                try:
                    save_config("brick_rater", new_cfg)
                    st.success("配置已保存！")
                except Exception as e:
                    st.error(f"保存失败: {e}")

            _render_brick_action_buttons("brick_rater")
        else:
            st.warning("未找到砖型图配置文件")
