# -*- coding: utf-8 -*-
"""
外观管理模块 — macOS Tahoe 风格主题配置、背景图管理、动态 CSS 生成。

配置存储在 .streamlit/config.toml 的 [appearance] 段：
    [appearance]
    theme_color = "#007AFF"
    background_image = ""
    glass_blur = 20
"""
from __future__ import annotations

import base64
import hashlib
import re
import time
import tomllib
from pathlib import Path

_BG_DIR = Path(__file__).resolve().parent.parent / "assets" / "backgrounds"
_STREAMLIT_DIR = Path(__file__).resolve().parent.parent.parent / ".streamlit"
_CONFIG_TOML = _STREAMLIT_DIR / "config.toml"

PRESET_COLORS = {
    "蓝色": "#007AFF",
    "紫色": "#5856D6",
    "绿色": "#34C759",
    "橙色": "#FF9500",
    "红色": "#FF3B30",
    "青色": "#5AC8FA",
    "粉色": "#FF2D55",
    "薄荷绿": "#30D158",
}

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5MB

_DEFAULTS = {
    "theme_color": "#007AFF",
    "background_image": "",
    "glass_blur": 20,
}

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


# ── 配置读写 ──────────────────────────────────────────

def load_appearance_config() -> dict:
    """读取 [appearance] 配置，缺失时返回默认值。"""
    if not _CONFIG_TOML.exists():
        return dict(_DEFAULTS)
    try:
        with open(_CONFIG_TOML, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError:
        return dict(_DEFAULTS)

    stored = data.get("appearance")
    if not isinstance(stored, dict):
        return dict(_DEFAULTS)

    result = dict(_DEFAULTS)
    tc = stored.get("theme_color", "")
    if isinstance(tc, str) and _COLOR_RE.match(tc):
        result["theme_color"] = tc
    bi = stored.get("background_image", "")
    if isinstance(bi, str):
        result["background_image"] = bi
    gb = stored.get("glass_blur")
    if isinstance(gb, (int, float)):
        result["glass_blur"] = int(gb)
    return result


def save_appearance_config(theme_color: str, background_image: str,
                           glass_blur: int) -> None:
    """保存外观配置到 config.toml，保留其它段不变。"""
    # 校验颜色格式
    if not _COLOR_RE.match(theme_color):
        theme_color = _DEFAULTS["theme_color"]

    glass_blur = max(0, min(40, int(glass_blur)))

    _STREAMLIT_DIR.mkdir(parents=True, exist_ok=True)

    content = ""
    if _CONFIG_TOML.exists():
        try:
            with open(_CONFIG_TOML, "rb") as f:
                tomllib.load(f)  # validate
            content = _CONFIG_TOML.read_text(encoding="utf-8")
        except tomllib.TOMLDecodeError:
            backup = _CONFIG_TOML.with_suffix(".toml.broken")
            _CONFIG_TOML.rename(backup)
            content = ""

    block = (
        f'\n[appearance]\n'
        f'theme_color = "{theme_color}"\n'
        f'background_image = "{background_image}"\n'
        f'glass_blur = {glass_blur}\n'
    )

    pattern = re.compile(
        r"^\[appearance\].*?(?=^\[|\Z)", re.MULTILINE | re.DOTALL
    )
    new_content, count = pattern.subn(block.strip(), content)
    if count == 0:
        new_content = content.rstrip("\n") + "\n" + block

    _CONFIG_TOML.write_text(new_content, encoding="utf-8")


# ── 背景图管理 ────────────────────────────────────────

def list_backgrounds() -> list[str]:
    """列出已上传的背景图文件名（排序）。"""
    if not _BG_DIR.exists():
        return []
    return sorted(
        f.name for f in _BG_DIR.iterdir()
        if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS
    )


def save_background(uploaded_file) -> str:
    """保存上传的背景图，返回文件名。

    Raises:
        ValueError: 格式不支持或文件过大。
    """
    if not _BG_DIR.exists():
        _BG_DIR.mkdir(parents=True, exist_ok=True)

    suffix = Path(uploaded_file.name).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("仅支持 JPG/PNG/WebP 格式")

    data = uploaded_file.read()
    if len(data) > MAX_FILE_SIZE:
        raise ValueError("图片大小不能超过 5MB")

    # 哈希 + 时间戳命名，防止冲突和路径遍历
    h = hashlib.sha256(data).hexdigest()[:12]
    stem = f"bg_{h}_{int(time.time())}"
    filename = f"{stem}{suffix}"
    (_BG_DIR / filename).write_bytes(data)
    return filename


def delete_background(filename: str, current_bg: str = "") -> tuple[bool, str]:
    """删除背景图。当前正在使用的禁止删除。

    Returns:
        (success, message)
    """
    # 安全检查：防止路径遍历
    if "/" in filename or "\\" in filename or not filename:
        return False, "无效的文件名"

    if filename == current_bg:
        return False, "当前正在使用的背景无法删除"

    target = _BG_DIR / filename
    if not target.exists():
        return False, "文件不存在"

    target.unlink()
    return True, f"已删除 {filename}"


# ── 动态 CSS 生成 ─────────────────────────────────────

def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """将 #RRGGBB 转为 (R, G, B)。"""
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _color_variants(hex_color: str) -> tuple[str, str]:
    """计算颜色的浅色/深色变体（亮度偏移 30%）。"""
    r, g, b = _hex_to_rgb(hex_color)
    # 浅色变体：向白色偏移
    lr = min(255, r + int((255 - r) * 0.3))
    lg = min(255, g + int((255 - g) * 0.3))
    lb = min(255, b + int((255 - b) * 0.3))
    # 深色变体：向黑色偏移
    dr = max(0, int(r * 0.7))
    dg = max(0, int(g * 0.7))
    db = max(0, int(b * 0.7))
    return f"#{lr:02X}{lg:02X}{lb:02X}", f"#{dr:02X}{dg:02X}{db:02X}"


def generate_theme_css(theme_color: str, background_image: str,
                       glass_blur: int) -> str:
    """根据配置生成动态 CSS 变量覆盖 + 背景图样式。"""
    # 校验
    if not _COLOR_RE.match(theme_color):
        theme_color = "#007AFF"
    glass_blur = max(0, min(40, int(glass_blur)))

    light_variant, dark_variant = _color_variants(theme_color)

    # 背景图 base64 编码
    bg_css = "none"
    if background_image:
        img_path = _BG_DIR / background_image
        if img_path.exists():
            try:
                img_data = img_path.read_bytes()
                suffix = img_path.suffix.lower()
                mime = {
                    ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                    ".png": "image/png", ".webp": "image/webp",
                }.get(suffix, "image/jpeg")
                b64 = base64.b64encode(img_data).decode("ascii")
                bg_css = f'url("data:{mime};base64,{b64}")'
            except OSError:
                bg_css = "none"

    return f"""<style>
:root {{
    --theme-color: {theme_color};
    --theme-color-light: {light_variant};
    --theme-color-dark: {dark_variant};
    --glass-blur: {glass_blur}px;
}}

/* 背景图 */
.stApp {{
    background-image: {bg_css} !important;
    background-size: cover !important;
    background-position: center !important;
    background-attachment: fixed !important;
}}

/* 背景遮罩层 — 保证内容可读性 */
.stApp::before {{
    content: "";
    position: fixed;
    top: 0; left: 0; right: 0; bottom: 0;
    background: rgba(255,255,255,0.6);
    z-index: 0;
    pointer-events: none;
}}

/* 主按钮使用主题色 */
.stButton > button[kind="primary"] {{
    background: var(--theme-color) !important;
    border: none !important;
    border-radius: var(--button-radius, 12px) !important;
    transition: background 0.2s ease;
}}
.stButton > button[kind="primary"]:hover {{
    background: var(--theme-color-dark) !important;
}}

/* 链接/选中态使用主题色 */
a {{
    color: var(--theme-color);
}}

/* 滑块主题色 */
.stSlider span[data-baseweb="slider"] div[role="slider"] {{
    background-color: var(--theme-color) !important;
}}
.stSlider span[data-baseweb="slider"] > div > div {{
    background: linear-gradient(
        to right,
        var(--theme-color) 0%,
        var(--theme-color) var(--slider-progress, 50%),
        #e0e0e0 var(--slider-progress, 50%),
        #e0e0e0 100%
    ) !important;
}}

/* Tabs 活动指示器 */
.stTabs [data-testid="stMarkdownContainer"] button[aria-selected="true"] {{
    color: var(--theme-color) !important;
}}
.stTabs div[data-testid="stMarkdownContainer"] div[aria-selected="true"] {{
    border-bottom-color: var(--theme-color) !important;
}}
.stTabs button[aria-selected="true"] {{
    border-bottom-color: var(--theme-color) !important;
}}

/* Checkbox / Radio 选中色 */
.stCheckbox input:checked + div {{
    border-color: var(--theme-color) !important;
    background-color: var(--theme-color) !important;
}}

/* Progress bar */
.stProgress > div > div > div {{
    background-color: var(--theme-color) !important;
}}

/* 暗色模式覆盖 */
@media (prefers-color-scheme: dark) {{
    .stApp::before {{
        background: rgba(0,0,0,0.5);
    }}
}}
</style>"""
