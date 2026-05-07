# -*- coding: utf-8 -*-
"""
AI多轮对话 — ChatGPT风格的对话界面
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

st.set_page_config(
    page_title="Stock_rater 股票评分系统",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# 自定义 CSS：固定底部输入区域
st.markdown("""
<style>
/* 固定底部输入区域的容器 */
.fixed-bottom-input {
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    background: white;
    padding: 10px 20px 20px 20px;
    border-top: 1px solid #e0e0e0;
    z-index: 999;
    box-shadow: 0 -2px 10px rgba(0,0,0,0.1);
}

/* 给消息列表底部留出空间，避免被固定区域遮挡 */
.main-chat-container {
    padding-bottom: 150px;
}
</style>
""", unsafe_allow_html=True)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from web.utils.auth import require_auth
require_auth()

from web.utils.llm_chat_service import (
    LLMChatService,
    DataReferenceService,
)

# ── 初始化 session_state ─────────────────────────────────────

if "chat_session_id" not in st.session_state:
    st.session_state.chat_session_id = None
if "chat_messages_cache" not in st.session_state:
    st.session_state.chat_messages_cache = {}

# ── 侧边栏：会话列表 ─────────────────────────────────────────

with st.sidebar:
    st.title("💬 AI对话")

    # 新建对话按钮
    if st.button("➕ 新建对话", use_container_width=True):
        personas = LLMChatService.list_personas()
        if personas:
            default_persona = personas[0]["key"]
        else:
            default_persona = "general"

        result = LLMChatService.create_session(
            title=f"新对话 {datetime.now().strftime('%m-%d %H:%M')}",
            persona_key=default_persona,
        )
        if result.get("status") == "success":
            st.session_state.chat_session_id = result["session_id"]
            st.rerun()
        else:
            st.error(f"创建会话失败: {result.get('error')}")

    st.divider()

    # 会话列表
    sessions = LLMChatService.list_sessions(include_archived=False, limit=50)

    if sessions:
        st.caption("会话列表")
        for session in sessions:
            session_id = session["id"]
            title = session["title"]
            is_current = st.session_state.chat_session_id == session_id

            col1, col2 = st.columns([4, 1])
            with col1:
                if st.button(
                    title,
                    key=f"session_{session_id}",
                    disabled=is_current,
                    use_container_width=True,
                ):
                    st.session_state.chat_session_id = session_id
                    st.rerun()
            with col2:
                if st.button(
                    "🗑️",
                    key=f"delete_{session_id}",
                    help="删除会话",
                ):
                    result = LLMChatService.delete_session(session_id)
                    if result.get("status") == "success":
                        if st.session_state.chat_session_id == session_id:
                            st.session_state.chat_session_id = None
                        st.rerun()
                    else:
                        st.error(f"删除失败: {result.get('error')}")

            # 显示会话信息
            if is_current:
                st.caption(f"✅ {session.get('total_messages', 0)} 条消息")
            else:
                st.caption(f"{session.get('total_messages', 0)} 条")
    else:
        st.info("暂无会话，点击上方按钮新建")

# ── 主区域 ────────────────────────────────────────────────────────

st.title("🤖 AI对话")

# 获取当前会话
current_session_id = st.session_state.chat_session_id
current_session = None
messages = []

if current_session_id:
    current_session = LLMChatService.get_session(current_session_id)
    if current_session:
        messages = LLMChatService.get_session_messages(current_session_id)

# 没有会话时显示空状态
if not current_session:
    st.info("👆 请先在左侧创建或选择一个会话")
    st.stop()

# 显示会话信息和统计
col1, col2, col3, col4 = st.columns(4)
with col1:
    st.caption(f"会话ID: {current_session_id}")
with col2:
    stats = LLMChatService.get_session_stats(current_session_id)
    st.metric("消息数", stats.get("total_messages", 0))
with col3:
    total_tokens = stats.get("total_tokens", 0)
    st.metric("Token消耗", f"{total_tokens:,}")
with col4:
    cost_cny = stats.get("total_cost_usd", 0) * 7
    st.metric("成本(估算)", f"~{cost_cny:.2f} CNY")

# 数据源选项（消息列表显示时使用）
data_source_options_display = {
    "rater": "📊 评分入口",
    "monitor": "📡 监控池",
    "weekly": "📅 周线定投",
    "position": "💼 持仓助手",
    "cloud": "☁️ 大盘云图",
}

st.divider()



# ── 消息列表 ────────────────────────────────────────────────────────

# 使用容器包裹消息列表，为底部固定区域留出空间
with st.container():
    st.markdown('<div class="main-chat-container">', unsafe_allow_html=True)
    
    if not messages:
        st.info("👋 开始对话吧！输入你的问题，AI会基于项目数据给出回答。")
    else:
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")

            with st.chat_message(role):
                st.markdown(content)

                # 显示思考过程（如果有）
                if msg.get("reasoning_content"):
                    with st.expander("🧠 思考过程"):
                        st.markdown(msg["reasoning_content"])

                # 显示数据引用标签
                if msg.get("data_ref"):
                    try:
                        ref_info = json.loads(msg["data_ref"])
                        sources = ref_info.get("sources", [])
                        if sources:
                            source_labels = [data_source_options_display.get(s, s) for s in sources]
                            st.caption(f"📎 引用数据: {', '.join(source_labels)}")
                    except json.JSONDecodeError:
                        pass
    
    st.markdown('</div>', unsafe_allow_html=True)

# ── 固定底部输入区域 ────────────────────────────────────────────────

# 加载人设和数据源选项
personas = LLMChatService.list_personas()
persona_options = {p["key"]: p["name"] for p in personas} if personas else {}
data_source_options = {
    "rater": "📊 评分入口",
    "monitor": "📡 监控池",
    "weekly": "📅 周线定投",
    "position": "💼 持仓助手",
    "cloud": "☁️ 大盘云图",
}

# 获取当前会话人设
current_persona_key = current_session.get("persona_key", "general")

# 初始化 session_state
if "chat_selected_persona" not in st.session_state:
    st.session_state.chat_selected_persona = current_persona_key
if "chat_selected_sources" not in st.session_state:
    st.session_state.chat_selected_sources = []

# 使用 CSS 固定的容器
st.markdown('<div class="fixed-bottom-input">', unsafe_allow_html=True)

# 控件行
col1, col2 = st.columns([1, 2])

with col1:
    if personas:
        selected_persona = st.selectbox(
            "🎭 人设",
            options=list(persona_options.keys()),
            format_func=lambda x: f"{persona_options.get(x, x)}",
            index=list(persona_options.keys()).index(current_persona_key)
            if current_persona_key in persona_options
            else 0,
            key="chat_persona_select",
        )
        
        if selected_persona != current_persona_key:
            result = LLMChatService.update_session_persona(current_session_id, selected_persona)
            if result.get("status") == "success":
                st.session_state.chat_selected_persona = selected_persona
                st.rerun()
            else:
                st.error(f"更新人设失败: {result.get('error')}")

with col2:
    selected_sources = st.multiselect(
        "📎 数据源",
        options=list(data_source_options.keys()),
        format_func=lambda x: f"{data_source_options.get(x, x)}",
        default=st.session_state.chat_selected_sources,
        key="chat_data_sources",
    )
    st.session_state.chat_selected_sources = selected_sources

# 输入框
prompt = st.chat_input("💬 输入你的问题...")

st.markdown('</div>', unsafe_allow_html=True)

if prompt:
    result = LLMChatService.send_message(
        session_id=current_session_id,
        user_content=prompt,
        data_sources=selected_sources if selected_sources else None,
    )

    if result.get("status") == "success":
        st.rerun()
    else:
        st.error(f"发送失败: {result.get('error')}")
