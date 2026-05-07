# -*- coding: utf-8 -*-
"""
配置管理页面 — 编辑项目配置文件（数据下载、账户安全）
"""
import sys
from pathlib import Path

import streamlit as st

st.set_page_config(
    page_title="Stock_rater 股票评分系统",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# 确保项目根目录在 sys.path
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from web.utils.auth import require_auth
require_auth()

from web.utils.config_manager import (
    load_config, save_config, save_as_default, restore_default,
    has_default, list_backups, restore_from_backup,
)

st.title("⚙️ 配置管理")
st.caption("编辑项目配置文件，修改后点击保存生效")

tab1, tab2, tab3 = st.tabs(["📡 数据下载", "🤖 LLM配置", "🔒 账户安全"])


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


# ══════════════════════════════════════════════════════
# Tab 1: fetch_kline.yaml (数据下载配置)
# ══════════════════════════════════════════════════════
with tab1:
    st.subheader("数据下载配置 (fetch_kline.yaml)")
    cfg = load_config("fetch_kline")

    if cfg:
        c1, c2 = st.columns(2)
        with c1:
            data_source = st.selectbox("数据源", ["tencent", "tushare"],
                                       index=["tencent", "tushare"].index(cfg.get("data_source", "tencent")))
            start = st.text_input("开始日期", value=str(cfg.get("start", "20251001")))
            end = st.text_input("结束日期", value=str(cfg.get("end", "today")))
        with c2:
            stocklist = st.text_input("股票列表文件路径", value=str(cfg.get("stocklist", "./pipeline/import.txt")))
            out = st.text_input("K线输出目录", value=str(cfg.get("out", "./data/raw")))
            workers = st.slider("并发线程数", 1, 32, int(cfg.get("workers", 8)))

        exclude_boards = st.multiselect("排除板块", ["gem", "star", "bj"],
                                        default=cfg.get("exclude_boards", []))

        # 腾讯配置
        st.markdown("**腾讯数据源配置**")
        tc = cfg.get("tencent", {})
        tc1, tc2 = st.columns(2)
        with tc1:
            rate_limit = st.number_input("请求间隔(秒)", value=float(tc.get("rate_limit_delay", 0.5)),
                                         min_value=0.1, step=0.1)
        with tc2:
            max_retries = st.number_input("最大重试次数", value=int(tc.get("max_retries", 3)),
                                          min_value=1, max_value=10)

        # Tushare 配置
        st.markdown("**Tushare 配置**")
        ts_cfg = cfg.get("tushare", {})
        token_value = st.text_input("Tushare Token",
                                     value=str(ts_cfg.get("token", "")),
                                     type="password")

        # 保存逻辑
        if st.session_state.pop(f"_save_fetch_kline", False):
            new_cfg = {
                "data_source": data_source, "start": start, "end": end,
                "stocklist": stocklist, "exclude_boards": exclude_boards,
                "out": out, "workers": workers,
                "tencent": {"rate_limit_delay": rate_limit, "max_retries": max_retries},
                "tushare": {"token": token_value},
            }
            try:
                save_config("fetch_kline", new_cfg)
                st.success("配置已保存！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("fetch_kline")
    else:
        st.warning("未找到配置文件")


# ══════════════════════════════════════════════════════
# Tab 2: LLM配置 — 集中式LLM提供商配置
# ══════════════════════════════════════════════════════
with tab2:
    st.subheader("LLM配置 (config/llm.yaml)")
    cfg = load_config("llm")

    if cfg:
        # Provider 选择
        provider = st.selectbox(
            "LLM提供商",
            ["zhipu", "openai", "deepseek"],
            index=["zhipu", "openai", "deepseek"].index(cfg.get("provider", "zhipu")),
            key="llm_provider",
        )

        # 模型选择（根据 provider 动态变化）
        if provider == "zhipu":
            model_options = ["glm-4-flash", "glm-4-plus", "glm-4-0520", "glm-5.1"]
            current_model = cfg.get(provider, {}).get("model", model_options[0])
            default_idx = model_options.index(current_model) if current_model in model_options else 0
            model = st.selectbox("模型", model_options, index=default_idx, key="llm_model")
        elif provider == "deepseek":
            model_options = ["deepseek-v4-flash", "deepseek-v4-pro"]
            current_model = cfg.get(provider, {}).get("model", model_options[0])
            default_idx = model_options.index(current_model) if current_model in model_options else 0
            model = st.selectbox("模型", model_options, index=default_idx, key="llm_model")
        else:  # openai - 支持自定义模型名（兼容各类 OpenAI 格式 API）
            current_model = cfg.get(provider, {}).get("model", "gpt-4o")
            model = st.text_input("模型", value=current_model, key="llm_model",
                                 help="输入模型名称，如 gpt-4o、gpt-4o-mini，或兼容 OpenAI 格式的其他模型")

        # API Key
        api_key = cfg.get(provider, {}).get("api_key", "")
        api_key = st.text_input(
            "API Key",
            value=api_key,
            type="password",
            help="填写对应 LLM 提供商的 API Key",
            key="llm_api_key",
        )

        # Base URL（OpenAI 和 DeepSeek 显示）
        base_url = ""
        if provider in ("openai", "deepseek"):
            help_text = "用于代理或 Azure OpenAI，留空使用默认端点" if provider == "openai" else "留空使用 https://api.deepseek.com"
            base_url = cfg.get(provider, {}).get("base_url", "")
            base_url = st.text_input(
                "Base URL（可选）",
                value=base_url,
                help=help_text,
                key="llm_base_url",
            )

        # 高级参数
        col1, col2 = st.columns(2)
        with col1:
            max_tokens = st.number_input(
                "最大Token数",
                min_value=256,
                max_value=32768,
                value=int(cfg.get(provider, {}).get("max_tokens", 4096)),
                step=256,
                key="llm_max_tokens",
            )
        with col2:
            temperature = st.slider(
                "Temperature",
                min_value=0.0,
                max_value=2.0,
                step=0.1,
                value=float(cfg.get(provider, {}).get("temperature", 0.3)),
                key="llm_temperature",
            )

        # Thinking 模式（OpenAI 和 DeepSeek 显示）
        thinking = False
        if provider in ("openai", "deepseek"):
            thinking = st.checkbox(
                "启用 Thinking 模式",
                value=bool(cfg.get(provider, {}).get("thinking", False)),
                help="启用后模型会先进行深度推理再输出结果，响应包含思考过程",
                key="llm_thinking",
            )

        # 连接测试按钮
        if st.button("🔗 测试连接", key="llm_test"):
            try:
                from pipeline.llm_client import create_provider
                test_cfg = {
                    "provider": provider,
                    provider: {
                        "api_key": api_key,
                        "model": model,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                    },
                }
                if provider in ("openai", "deepseek") and base_url:
                    test_cfg[provider]["base_url"] = base_url
                if provider in ("openai", "deepseek"):
                    test_cfg[provider]["thinking"] = thinking

                llm = create_provider(test_cfg)
                response = llm.chat("你是一个测试助手。", "你好，请回复'测试成功'。")
                st.success(f"连接测试成功！\n响应: {response.content[:100]}...")
            except Exception as e:
                st.error(f"连接测试失败: {e}")

        # 保存逻辑
        if st.session_state.pop("_save_llm", False):
            new_cfg = {
                "provider": provider,
                "zhipu": cfg.get("zhipu", {
                    "api_key": "${ZHIPU_API_KEY}",
                    "model": "glm-4-flash",
                    "max_tokens": 4096,
                    "temperature": 0.3,
                }),
                "openai": cfg.get("openai", {
                    "api_key": "${OPENAI_API_KEY}",
                    "model": "gpt-4o",
                    "base_url": "",
                    "max_tokens": 4096,
                    "temperature": 0.3,
                    "thinking": False,
                }),
                "deepseek": cfg.get("deepseek", {
                    "api_key": "${DEEPSEEK_API_KEY}",
                    "model": "deepseek-v4-flash",
                    "base_url": "https://api.deepseek.com",
                    "max_tokens": 4096,
                    "temperature": 0.3,
                    "thinking": False,
                }),
            }
            # 更新当前 provider 的配置
            new_cfg[provider]["api_key"] = api_key
            new_cfg[provider]["model"] = model
            new_cfg[provider]["max_tokens"] = max_tokens
            new_cfg[provider]["temperature"] = temperature
            if provider in ("openai", "deepseek") and base_url:
                new_cfg[provider]["base_url"] = base_url
            if provider in ("openai", "deepseek"):
                new_cfg[provider]["thinking"] = thinking

            try:
                save_config("llm", new_cfg)
                st.success("LLM配置已保存！")
            except Exception as e:
                st.error(f"保存失败: {e}")

        _render_action_buttons("llm")
    else:
        st.info("LLM配置文件不存在，将在首次使用时自动创建。")


# ══════════════════════════════════════════════════════
# Tab 3: 账户安全 — 修改密码
# ══════════════════════════════════════════════════════
with tab3:
    st.subheader("账户安全")

    current_user = st.session_state.get('username', '')
    st.markdown(f"**当前用户:** `{current_user}`")

    with st.form("change_password_form"):
        old_pass = st.text_input("当前密码", type="password")
        new_pass = st.text_input("新密码", type="password")
        confirm_pass = st.text_input("确认新密码", type="password")
        submitted = st.form_submit_button("修改密码", type="primary")

    if submitted:
        if not old_pass or not new_pass:
            st.error("密码不能为空")
        elif new_pass != confirm_pass:
            st.error("两次新密码不一致")
        elif len(new_pass) < 6:
            st.error("新密码长度至少 6 位")
        else:
            from web.utils.auth import change_password
            ok, msg = change_password(old_pass, new_pass)
            if ok:
                st.success(msg)
            else:
                st.error(msg)
