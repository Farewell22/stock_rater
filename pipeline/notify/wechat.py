"""微信通知实现"""
import logging
from typing import Dict
from .base import BaseNotifier

logger = logging.getLogger(__name__)


class WechatNotifier(BaseNotifier):
    """微信机器人通知"""

    def __init__(self, config: Dict):
        super().__init__(config)
        self.webhook_url = config.get("webhook_url")
        if not self.webhook_url:
            raise ValueError("微信通知需要配置 webhook_url")

    def send(self, title: str, content: str) -> bool:
        """发送微信通知"""
        if not self.enabled:
            logger.debug(f"微信通知已禁用: {self.name}")
            return True

        plain_content = self._convert_content_to_plain(content)
        payload = {
            "msgtype": "text",
            "text": {
                "content": f"{title}\n\n{plain_content}"
            }
        }

        logger.info(f"发送微信通知: {title}")
        return self._send_request(self.webhook_url, payload)

    def send_text(self, content: str) -> bool:
        """发送文本消息"""
        if not self.enabled:
            return True

        payload = {
            "msgtype": "text",
            "text": {
                "content": content
            }
        }

        return self._send_request(self.webhook_url, payload)

    # ── Markdown → 纯文本转换 ──────────────────────────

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

    def _convert_content_to_plain(self, content: str) -> str:
        """将 Markdown 表格内容转换为适合微信气泡显示的紧凑纯文本。

        转换规则：
        - 表格块 → 每只股票 2-3 行的紧凑格式
        - ### 标题 → 去掉 ### 前缀
        - **bold** → 去掉星号
        - > 引用 → 去掉 > 前缀
        """
        lines = content.split('\n')
        if not content or (len(lines) == 1 and lines[0] == ''):
            return ''
        result = []
        i = 0
        while i < len(lines):
            if self._is_table_start(lines, i):
                # 收集整个表格块
                table_lines = []
                while i < len(lines) and lines[i].strip().startswith('|'):
                    table_lines.append(lines[i])
                    i += 1
                self._render_table_plain(table_lines, result)
            else:
                line = lines[i]
                stripped = line.strip()
                if stripped.startswith('### '):
                    result.append(stripped[4:])
                elif stripped.startswith('> '):
                    text = stripped[2:]
                    text = text.replace('**', '')
                    result.append(text)
                elif stripped == '':
                    result.append('')
                else:
                    result.append(stripped.replace('**', ''))
                i += 1
        return '\n'.join(result)

    def _render_table_plain(self, table_lines: list[str],
                            result: list[str]) -> None:
        """将表格行解析为紧凑纯文本追加到 result。"""
        if len(table_lines) < 3:
            # 只有表头无数据，跳过
            return

        headers = self._parse_table_row(table_lines[0])
        data_rows = table_lines[2:]

        # 定位"代码"和"名称"列索引
        code_idx = next((j for j, h in enumerate(headers)
                         if '代码' in h or 'code' in h.lower()), 0)
        name_idx = next((j for j, h in enumerate(headers)
                         if '名称' in h or 'name' in h.lower()), -1)

        # 其余列（用于缩进行）
        other_indices = [j for j in range(len(headers))
                         if j != code_idx and j != name_idx]

        for row_str in data_rows:
            cells = self._parse_table_row(row_str)
            if len(cells) <= code_idx:
                continue

            # 第一行：代码 + 名称
            code = cells[code_idx] if code_idx < len(cells) else ''
            name = cells[name_idx] if name_idx >= 0 and name_idx < len(cells) else ''
            line = f"{code} {name}" if name else code
            result.append(line.strip())

            # 缩进行：其余列信息，每行 2 个
            pairs = []
            for j in other_indices:
                if j < len(cells):
                    label = headers[j] if j < len(headers) else ''
                    value = cells[j]
                    pairs.append(f"{label}: {value}")
            # 每行 2 个 pair
            for k in range(0, len(pairs), 2):
                chunk = pairs[k]
                if k + 1 < len(pairs):
                    chunk += f" | {pairs[k + 1]}"
                result.append(f"  {chunk}")

        result.append('')
