# -*- coding: utf-8 -*-
"""
Authentication utilities — single-user login for Stock_rater web UI.

Credentials are stored in .streamlit/config.toml under [auth]:
    [auth]
    username = "admin"
    password_hash = "<sha256-hex-of-password>"
"""
from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

_STREAMLIT_DIR = Path(__file__).resolve().parent.parent.parent / ".streamlit"
_CONFIG_TOML = _STREAMLIT_DIR / "config.toml"


def hash_password(password: str) -> str:
    """Return SHA-256 hex digest of the password."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def read_auth_config() -> dict[str, str] | None:
    """Read [auth] section from config.toml.

    Returns dict with 'username' and 'password_hash', or None if missing/invalid.
    """
    if not _CONFIG_TOML.exists():
        return None
    try:
        with open(_CONFIG_TOML, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError:
        return None
    auth = data.get("auth")
    if not auth or not isinstance(auth, dict):
        return None
    if not auth.get("username") or not auth.get("password_hash"):
        return None
    return {"username": auth["username"], "password_hash": auth["password_hash"]}


def is_auth_configured() -> bool:
    """Check if credentials have been set up."""
    return read_auth_config() is not None


def verify_password(username: str, password: str) -> bool:
    """Verify username and password against stored credentials."""
    auth = read_auth_config()
    if auth is None:
        return False
    return (
        auth["username"] == username
        and auth["password_hash"] == hash_password(password)
    )


def write_auth_config(username: str, password_hash: str) -> None:
    """Write or update [auth] section in config.toml.

    Preserves other sections (e.g. [server]).
    """
    _STREAMLIT_DIR.mkdir(parents=True, exist_ok=True)

    content = ""
    if _CONFIG_TOML.exists():
        # Backup if file is corrupted
        try:
            with open(_CONFIG_TOML, "rb") as f:
                tomllib.load(f)  # validate
            content = _CONFIG_TOML.read_text(encoding="utf-8")
        except tomllib.TOMLDecodeError:
            backup = _CONFIG_TOML.with_suffix(".toml.broken")
            _CONFIG_TOML.rename(backup)
            content = ""

    auth_block = f'\n[auth]\nusername = "{username}"\npassword_hash = "{password_hash}"\n'

    # Replace existing [auth] block or append
    pattern = re.compile(r"^\[auth\].*?(?=^\[|\Z)", re.MULTILINE | re.DOTALL)
    new_content, count = pattern.subn(auth_block.strip(), content)
    if count == 0:
        new_content = content.rstrip("\n") + "\n" + auth_block

    _CONFIG_TOML.write_text(new_content, encoding="utf-8")


def setup_initial_auth(username: str, password: str) -> None:
    """Set up initial admin credentials."""
    write_auth_config(username, hash_password(password))


def change_password(current_password: str, new_password: str) -> tuple[bool, str]:
    """Change password after verifying the current one.

    Returns (success, message).
    """
    auth = read_auth_config()
    if auth is None:
        return False, "账户配置异常，无法修改密码"
    if auth["password_hash"] != hash_password(current_password):
        return False, "当前密码错误"
    write_auth_config(auth["username"], hash_password(new_password))
    return True, "密码修改成功"


def require_auth() -> None:
    """Page-level auth guard. Call at the top of each page file.

    If not authenticated, shows login form and calls st.stop().
    """
    import streamlit as st

    if st.session_state.get("authenticated"):
        return

    # ── 首次使用引导 ──
    if not is_auth_configured():
        st.markdown('<div class="login-card">', unsafe_allow_html=True)
        st.markdown("### 📈 Stock_rater")
        st.markdown("首次使用 — 请设置管理员账户")
        st.markdown('</div>', unsafe_allow_html=True)

        with st.form("first_run_setup"):
            new_user = st.text_input("用户名")
            new_pass = st.text_input("密码", type="password")
            new_pass2 = st.text_input("确认密码", type="password")
            if st.form_submit_button("创建账户", type="primary"):
                if not new_user or not new_pass:
                    st.error("用户名和密码不能为空")
                elif new_pass != new_pass2:
                    st.error("两次密码不一致")
                elif len(new_pass) < 6:
                    st.error("密码长度至少 6 位")
                else:
                    setup_initial_auth(new_user, new_pass)
                    st.session_state["authenticated"] = True
                    st.session_state["username"] = new_user
                    st.rerun()
        st.stop()

    # ── 登录表单 ──
    st.markdown('<div class="login-card">', unsafe_allow_html=True)
    st.markdown("### 📈 Stock_rater")
    st.caption("Z哥战法股票评分系统")
    st.markdown('</div>', unsafe_allow_html=True)

    with st.form("login_form"):
        username = st.text_input("用户名")
        password = st.text_input("密码", type="password")
        if st.form_submit_button("登录", type="primary"):
            if verify_password(username, password):
                st.session_state["authenticated"] = True
                st.session_state["username"] = username
                st.rerun()
            else:
                st.error("用户名或密码错误")
    st.stop()
