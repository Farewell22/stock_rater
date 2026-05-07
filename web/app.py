# -*- coding: utf-8 -*-
"""
Stock_rater 股票评分系统 — 前端管理入口

启动方式: streamlit run web/app.py
"""
import sys
from pathlib import Path

import streamlit as st

# 将项目根目录加入 sys.path，使 web 模块能 import pipeline
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# ---------- 页面配置 ----------
st.set_page_config(
    page_title="Stock_rater 股票评分系统",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------- 自定义 CSS ----------
_CSS_FILE = Path(__file__).parent / "assets" / "style.css"
if _CSS_FILE.exists():
    st.markdown(f"<style>{_CSS_FILE.read_text(encoding='utf-8')}</style>",
                unsafe_allow_html=True)

# ---------- 认证拦截 ----------
from web.utils.auth import require_auth
require_auth()

# ---------- 调度器初始化 ----------
from web.utils.scheduler_service import get_scheduler
get_scheduler()  # 触发单例创建和启动

# ---------- 侧边栏（已登录） ----------
with st.sidebar:
    st.title("📈 Stock_rater")
    st.caption("Z哥战法股票评分系统")
    st.divider()
    st.markdown("---")
    st.caption(f"👤 {st.session_state.get('username', '')}")
    if st.button("🚪 退出登录"):
        st.session_state.clear()
        st.rerun()
