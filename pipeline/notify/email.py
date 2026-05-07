"""QQ邮箱通知实现"""
import html
import logging
import smtplib
import ssl
import os
import re
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header
from email.utils import formataddr
from typing import Dict, List, Union
from datetime import datetime

from .base import BaseNotifier

logger = logging.getLogger(__name__)


class EmailNotifier(BaseNotifier):
    """QQ邮箱通知器

    支持通过QQ邮箱SMTP服务发送邮件通知
    需要使用QQ邮箱授权码而非登录密码
    """

    SMTP_HOST = "smtp.qq.com"
    SMTP_PORT = 465

    def __init__(self, config: Dict):
        super().__init__(config)

        self.email = self._resolve_env_var(config.get("email"))
        self.password = self._resolve_env_var(config.get("password"))
        self.to_emails = self._resolve_to_emails(config.get("to_emails", []))

        self.use_ssl = config.get("use_ssl", True)
        self.smtp_host = config.get("smtp_host", self.SMTP_HOST)
        self.smtp_port = config.get("smtp_port", self.SMTP_PORT)

        if not self.email:
            raise ValueError("邮箱通知需要配置 email（发件人邮箱）")
        if not self.password:
            raise ValueError("邮箱通知需要配置 password（授权码）")
        if not self.to_emails:
            raise ValueError("邮箱通知需要配置 to_emails（收件人列表）")

        logger.info(f"EmailNotifier 初始化完成: {self.email} -> {self.to_emails}")

    def _resolve_env_var(self, value: str) -> str:
        """解析环境变量，支持 ${ENV_VAR} 或 ${ENV_VAR:-default}"""
        if not value:
            return value

        pattern = r'\$\{([^}:]+)(?::-([^}]*))?\}'

        def replace_env_var(match):
            env_name = match.group(1)
            default_value = match.group(2) or ""
            return os.environ.get(env_name, default_value)

        return re.sub(pattern, replace_env_var, value)

    def _resolve_to_emails(self, to_emails: Union[str, List[str]]) -> List[str]:
        """解析收件人列表"""
        if isinstance(to_emails, str):
            emails = [e.strip() for e in to_emails.split(",")]
            return [self._resolve_env_var(e) for e in emails if e]
        return [self._resolve_env_var(e) for e in to_emails if e]

    def send(self, title: str, content: str) -> bool:
        """发送邮件通知"""
        if not self.enabled:
            logger.debug(f"邮件通知已禁用: {self.name}")
            return True

        logger.info(f"发送邮件通知: {title}")

        for attempt in range(self.max_retries):
            try:
                result = self._send_email(title, content)
                if result:
                    logger.info(f"邮件发送成功: {title} -> {self.to_emails}")
                    return True
            except Exception as e:
                logger.error(
                    f"邮件发送失败 (尝试 {attempt + 1}/{self.max_retries}): {e}"
                )
                if attempt < self.max_retries - 1:
                    continue
                return False

        return False

    def _send_email(self, title: str, content: str) -> bool:
        """实际发送邮件"""
        message = MIMEMultipart("alternative")
        message["From"] = formataddr(("StockMonitor", self.email))
        message["To"] = ",".join(self.to_emails)
        message["Subject"] = Header(title, "utf-8")

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        text_content = f"{content}\n\n发送时间: {timestamp}"
        message.attach(MIMEText(text_content, "plain", "utf-8"))

        html_content = self._format_html_content(title, content, timestamp)
        message.attach(MIMEText(html_content, "html", "utf-8"))

        if self.use_ssl:
            context = ssl.create_default_context()
            smtp = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=self.timeout, context=context)
        else:
            smtp = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=self.timeout)

        try:
            smtp.login(self.email, self.password)
            smtp.sendmail(self.email, self.to_emails, message.as_string())
            return True
        finally:
            smtp.quit()

    def _format_html_content(self, title: str, content: str, timestamp: str) -> str:
        """格式化HTML邮件内容，根据信号类型应用不同颜色"""
        is_b1 = "B1" in title
        is_b2 = "B2" in title

        if is_b1:
            bg_color = "#e8f5e9"
            border_color = "#4caf50"
            emoji = "🎯"
        elif is_b2:
            bg_color = "#e3f2fd"
            border_color = "#2196f3"
            emoji = "🚀"
        else:
            bg_color = "#f5f5f5"
            border_color = "#607d8b"
            emoji = "📊"

        content_html = self._build_content_html(content)

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
        </head>
        <body style="font-family: Arial, sans-serif; padding: 20px;">
            <div style="max-width: 600px; margin: 0 auto;
                        background-color: {bg_color};
                        border-left: 4px solid {border_color};
                        padding: 20px;
                        border-radius: 5px;">
                <h2 style="margin-top: 0; color: #333;">
                    {emoji} {title}
                </h2>
                <div style="color: #666; line-height: 1.6; margin: 20px 0;">
                    {content_html}
                </div>
                <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                <p style="color: #999; font-size: 12px;">
                    发送时间: {timestamp}<br>
                    来自: StockMonitor 股票池监控系统
                </p>
            </div>
        </body>
        </html>
        """
        return html

    # ── Markdown → HTML 转换 ─────────────────────────────

    @staticmethod
    def _is_table_start(lines: list[str], idx: int) -> bool:
        """判断 idx 是否指向 Markdown 表格的标题行（下一行是 |--- 分隔行）。"""
        return (idx + 1 < len(lines)
                and lines[idx].strip().startswith('|')
                and lines[idx + 1].strip().startswith('|')
                and '---' in lines[idx + 1])

    @staticmethod
    def _parse_table_row(row_str: str) -> list[str]:
        """解析 | 分隔的 Markdown 表格行。"""
        return [cell.strip() for cell in row_str.strip().strip('|').split('|')]

    def _build_html_table(self, table_lines: list[str]) -> str:
        """将 Markdown 表格行列表转换为 HTML <table>。"""
        if not table_lines:
            return ""

        header_cells = self._parse_table_row(table_lines[0])
        # 跳过第2行（分隔行），第3行起为数据行
        data_rows = table_lines[2:]

        html_parts = ['<table style="border-collapse:collapse;width:100%;margin:10px 0;">']

        # <thead>
        html_parts.append('<thead><tr>')
        for cell in header_cells:
            escaped = html.escape(cell)
            html_parts.append(
                f'<th style="padding:8px;border:1px solid #ddd;background:#f2f2f2;'
                f'text-align:left;font-weight:bold;">{escaped}</th>'
            )
        html_parts.append('</tr></thead>')

        # <tbody>
        if data_rows:
            html_parts.append('<tbody>')
            for i, row_str in enumerate(data_rows):
                cells = self._parse_table_row(row_str)
                bg = '#ffffff' if i % 2 == 0 else '#f9f9f9'
                html_parts.append(f'<tr style="background-color:{bg};">')
                for j, cell in enumerate(cells):
                    escaped = html.escape(cell)
                    html_parts.append(
                        f'<td style="padding:8px;border:1px solid #ddd;'
                        f'text-align:left;">{escaped}</td>'
                    )
                html_parts.append('</tr>')
            html_parts.append('</tbody>')

        html_parts.append('</table>')
        return ''.join(html_parts)

    def _build_content_html(self, content: str) -> str:
        """将 Markdown 内容转换为邮件适配的 HTML。

        处理逻辑：
        - Markdown 表格块 → HTML <table>
        - ### 标题 → <h3>
        - > 引用 → 斜体 <p>
        - **bold** → <strong>
        - 普通行 → <p> 或 <br>
        """
        lines = content.split('\n')
        if not content or (len(lines) == 1 and lines[0] == ''):
            return ''
        result_parts = []
        i = 0
        while i < len(lines):
            if self._is_table_start(lines, i):
                # 收集整个表格块
                table_lines = []
                while i < len(lines) and lines[i].strip().startswith('|'):
                    table_lines.append(lines[i])
                    i += 1
                result_parts.append(self._build_html_table(table_lines))
            else:
                line = lines[i]
                stripped = line.strip()
                if stripped == '':
                    result_parts.append('<br>')
                elif stripped.startswith('### '):
                    text = html.escape(stripped[4:])
                    result_parts.append(f'<h3 style="margin:16px 0 8px;color:#333;">{text}</h3>')
                elif stripped.startswith('> '):
                    text = html.escape(stripped[2:])
                    # 处理 > 行中的 **bold**
                    text = self._replace_bold(text)
                    result_parts.append(
                        f'<p style="margin:4px 0;font-style:italic;color:#666;">{text}</p>'
                    )
                else:
                    text = html.escape(stripped)
                    text = self._replace_bold(text)
                    result_parts.append(
                        f'<p style="margin:4px 0;line-height:1.6;color:#333;">{text}</p>'
                    )
                i += 1
        return '\n'.join(result_parts)

    @staticmethod
    def _replace_bold(text: str) -> str:
        """将 HTML 已转义文本中的 **bold** 替换为 <strong>。"""
        return re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)
