"""获取并翻译 Zed Release Notes"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .utils import AIConfig

log = logging.getLogger(__name__)

_SYSTEM_PROMPT = """你是一个专业的技术文档翻译员。请将以下 Zed 编辑器的英文 Release Notes 翻译为{lang}。

翻译规则:
1. 保留所有 Markdown 格式（标题、列表、链接、代码块、图片等）
2. 保留所有 GitHub 用户名（@xxx）、PR 编号（#xxx）、链接 URL 不翻译
3. 技术术语如无通用译法则保留英文（如 LSP、GPU、WebSocket 等）
4. 保持简洁专业的技术文档风格
5. 直接输出翻译结果，不要添加说明或注释"""

_LANG_NAMES: dict[str, str] = {
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "ja": "日本語",
    "ko": "한국어",
}


def _count_translation_keys(translation_file: str) -> int:
    """统计翻译 JSON 文件中的翻译键总数"""
    p = Path(translation_file)
    if not p.exists():
        return 0
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return sum(len(v) for v in data.values() if isinstance(v, dict))
    except Exception as e:
        log.warning("读取翻译文件失败: %s", e)
        return 0


def _build_project_header(
    version: str, lang: str, key_count: int,
) -> str:
    """生成项目说明头部"""
    lang_name = _LANG_NAMES.get(lang, lang)
    lang_lower = lang.lower()

    lines = [
        f"## ZedG {version}",
        "",
        f"> [Zed](https://zed.dev) 编辑器的{lang_name}本地化构建版本，"
        "由 [zed-globalization](https://github.com/zhtshan/zed-globalization) "
        "自动翻译并编译。",
        "",
        f"**目标语言**: {lang_name} (`{lang}`)",
        "",
        f"**翻译键数**: {key_count:,}" if key_count else "",
        "",
        "**本补丁做了什么**：通过 AI 自动提取 Zed 源码中的用户可见字符串，"
        f"翻译为{lang_name}后直接替换源码并重新编译，"
        "无需运行时 i18n 框架，零性能开销。",
        "",
        "### ZedG 功能补丁",
        "",
        "除本地化外，本版本还内置三个 ZedG 功能补丁：",
        "",
        "- **最近项目排序**：侧边栏「最近项目」弹窗支持自动排序"
        "（最近使用 / 名称 A-Z / 名称 Z-A）和右键手动排序（上移 / 下移 / 置顶）；"
        "标题栏项目弹窗「This Window」中的项目悬停时可置顶、上移、下移。"
        "排序偏好保存在 Zed 配置目录的 `zedg-recent-projects-sort.json`。",
        "- **项目重命名**：标题栏项目弹窗「This Window」中的项目悬停时显示铅笔按钮，"
        "可自定义项目显示名（只改显示名，不改磁盘目录；留空恢复默认）。"
        "名称保存在 Zed 配置目录的 `zedg-project-names.json`。",
        "- **新建线程菜单**：对话线程侧边栏项目标题的「+」点击后弹出菜单，"
        "可选择 Zed Agent、终端或已安装的外部 Agent，与对话窗口右上角的「+」一致。",
        "",
        "### 安装方式",
        "",
        "**macOS (Apple Silicon)**",
        "",
        "Homebrew（推荐）：",
        "```bash",
        "# 首次安装",
        "brew tap zhtshan/zedg && brew install --cask zedg",
        "",
        "# 更新",
        "brew update && brew upgrade --cask zedg",
        "```",
        "",
        "DMG 手动安装：从上方下载 DMG，打开后将 ZedG 拖入 Applications。"
        "首次打开如提示「应用已损坏」，执行：",
        "```bash",
        "sudo xattr -rd com.apple.quarantine /Applications/ZedG.app",
        "```",
        "",
        "**Linux (x86_64)**",
        "```bash",
        f"# deb 包安装",
        f"sudo dpkg -i zedg-{lang_lower}-linux-x86_64-{version}.deb",
        "",
        f"# 或解压 tar.gz",
        f"sudo tar -xzf zedg-{lang_lower}-linux-x86_64-{version}.tar.gz -C /",
        "```",
        "",
        "**Windows (x86_64 / ARM64)**",
        "",
        "Scoop（推荐）：",
        "```powershell",
        "# 首次安装",
        "scoop bucket add zedg https://github.com/zhtshan/scoop-zedg",
        "scoop install zedg",
        "",
        "# 更新",
        "scoop update zedg",
        "```",
        "",
        "MSI 安装包：从上方下载对应架构的 `.msi` 文件，双击安装，支持静默安装：",
        "```powershell",
        f"msiexec /i zedg-{lang_lower}-windows-x86_64-{version}.msi /quiet",
        "```",
        "",
        "或解压 zip 后直接运行 `ZedG.exe`。",
        "",
        "---",
        "",
    ]
    return "\n".join(line for line in lines if line is not None)


def fetch_release_notes(version: str) -> str:
    """从 GitHub API 获取 Zed 指定版本的 Release Notes

    匿名请求在 GitHub Actions 共享 IP 上易触发 60 次/小时限流，
    有 GH_TOKEN/GITHUB_TOKEN 时带上认证（5000 次/小时）。
    """
    import os
    import time
    import urllib.request

    url = f"https://api.github.com/repos/zed-industries/zed/releases/tags/{version}"
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read()).get("body", "")
            if body:
                log.info("获取到 Release Notes (来源: %s)", url)
                return body
            log.warning("Release Notes 为空: %s", url)
            return ""
        except Exception as e:
            log.warning("请求失败 (第%d次) %s: %s", attempt, url, e)
            if attempt < _MAX_RETRIES:
                time.sleep(10 * attempt)
    return ""


_MAX_CHUNK_CHARS = 5000
_MAX_RETRIES = 3

_SPLIT_PATTERNS = [
    r"(?=^## )",   # 二级标题
    r"(?=^### )",  # 三级标题
    r"(?=^\n\n)",  # 空行段落
]


def _split_md(text: str, level: int = 0) -> list[str]:
    """按 Markdown 结构逐级拆分，level 越大粒度越细"""
    import re

    if level >= len(_SPLIT_PATTERNS):
        return [text] if text.strip() else []
    parts = re.split(_SPLIT_PATTERNS[level], text, flags=re.MULTILINE)
    return [p for p in parts if p.strip()]


def _merge_chunks(sections: list[str], limit: int) -> list[str]:
    """合并小段落到不超过 limit 的块"""
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for sec in sections:
        if buf and buf_len + len(sec) > limit:
            chunks.append("\n".join(buf))
            buf, buf_len = [], 0
        buf.append(sec)
        buf_len += len(sec)
    if buf:
        chunks.append("\n".join(buf))
    return chunks


def _call_ai(
    client: object, model: str, system: str, text: str,
) -> str:
    resp = client.chat.completions.create(  # type: ignore[attr-defined]
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ],
        temperature=0,
    )
    return (resp.choices[0].message.content or "").strip()


def _translate_with_retry(
    chunk: str, lang: str, ai_cfg: AIConfig,
    client: object, split_level: int = 0,
) -> str:
    """翻译单个块，失败重试 3 次；仍失败则拆更细再各重试 3 次"""
    system = _SYSTEM_PROMPT.format(lang=lang)

    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            result = _call_ai(client, ai_cfg.model, system, chunk)
            if result:
                return result
        except Exception as e:
            log.warning(
                "翻译失败 (level=%d, 第%d次, %d字符): %s",
                split_level, attempt, len(chunk), e,
            )

    next_level = split_level + 1
    if next_level < len(_SPLIT_PATTERNS):
        log.info("重试耗尽，拆分更细 (level %d→%d) 再翻译", split_level, next_level)
        subs = _split_md(chunk, next_level)
        sub_chunks = _merge_chunks(subs, _MAX_CHUNK_CHARS)
        parts: list[str] = []
        for sub in sub_chunks:
            parts.append(
                _translate_with_retry(sub, lang, ai_cfg, client, next_level),
            )
        return "\n\n".join(parts)

    log.warning("所有重试与拆分均失败，回退使用原文 (%d 字符)", len(chunk))
    return chunk


def translate_notes(
    notes: str, lang: str, ai_cfg: AIConfig,
) -> str:
    """调用 AI 翻译 Release Notes，过长时按 Markdown 段落分批翻译"""
    from openai import OpenAI

    client = OpenAI(base_url=ai_cfg.base_url, api_key=ai_cfg.api_key)

    if len(notes) <= _MAX_CHUNK_CHARS:
        result = _translate_with_retry(notes, lang, ai_cfg, client)
        if result:
            log.info("Release Notes 翻译完成 (%d 字符)", len(result))
        return result

    log.info("Release Notes 过长 (%d 字符)，按段落分批翻译", len(notes))
    sections = _split_md(notes, level=0)
    chunks = _merge_chunks(sections, _MAX_CHUNK_CHARS)

    translated: list[str] = []
    for i, chunk in enumerate(chunks, 1):
        log.info("翻译段落 %d/%d (%d 字符)", i, len(chunks), len(chunk))
        translated.append(
            _translate_with_retry(chunk, lang, ai_cfg, client),
        )

    final = "\n\n".join(translated)
    log.info("分批翻译完成 (%d 段，%d 字符)", len(chunks), len(final))
    return final


def generate_release_body(
    version: str,
    lang: str,
    ai_cfg: AIConfig,
    output: str,
    translation_file: str = "",
) -> None:
    """获取、翻译并保存 Release Notes（含项目说明头部）"""
    key_count = (
        _count_translation_keys(translation_file) if translation_file else 0
    )
    header = _build_project_header(version, lang, key_count)

    notes = fetch_release_notes(version)
    parts: list[str] = [header]

    if notes:
        parts.append("## Zed 官方更新日志\n")
        translated = translate_notes(notes, lang, ai_cfg)
        if translated:
            parts.append(translated)
        else:
            log.warning("翻译失败，使用英文原文")
            parts.append(notes)
    else:
        log.warning("未获取到 Release Notes")
        parts.append(
            f"查看官方更新日志: "
            f"https://github.com/zed-industries/zed/releases/tag/{version}"
        )

    Path(output).write_text("\n".join(parts), encoding="utf-8")
    log.info("Release body 已保存: %s", output)


def run(args: argparse.Namespace) -> None:
    """CLI 入口"""
    ai_cfg = AIConfig(
        base_url=args.base_url, api_key=args.api_key,
        model=args.model, concurrency=args.concurrency,
    )
    ai_cfg.validate()
    translation_file = getattr(args, "translation_file", "") or ""
    generate_release_body(
        args.version, args.lang, ai_cfg, args.output, translation_file,
    )
