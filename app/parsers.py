"""
共读系统 — 导入解析器
支持：TXT 纯文本、微信读书 Markdown 笔记
"""

import re
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ParsedParagraph:
    index: int
    content: str
    chapter: str = ""
    is_heading: bool = False


@dataclass
class ParsedAnnotation:
    paragraph_index: Optional[int]  # 如果能匹配到段落
    content: str                    # 想法/评论内容
    highlight: str = ""             # 原文划线
    style: int = 0                  # 划线样式
    chapter: str = ""


@dataclass
class ParsedBook:
    title: str
    author: str = ""
    source: str = "upload"
    paragraphs: list[ParsedParagraph] = field(default_factory=list)
    annotations: list[ParsedAnnotation] = field(default_factory=list)


# ──────────────────────────────────────────────
# TXT 解析器
# ──────────────────────────────────────────────

def parse_txt(text: str, title: str = "未命名") -> ParsedBook:
    """
    解析纯文本文件
    - 按空行分段
    - 短行（<20字且不含句号）识别为标题
    """
    lines = text.split("\n")
    paragraphs = []
    current = []

    def flush():
        if current:
            content = " ".join(current).strip()
            if content:
                paragraphs.append(content)
            current.clear()

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush()
        else:
            current.append(stripped)
    flush()

    # 识别章节标题
    parsed = []
    current_chapter = ""
    for i, text_content in enumerate(paragraphs):
        is_heading = (
            len(text_content) < 30
            and "。" not in text_content
            and ("第" in text_content or "章" in text_content
                 or "卷" in text_content or "篇" in text_content
                 or re.match(r'^[一二三四五六七八九十\d]+[、.\s]', text_content)
                 or (len(text_content) < 15 and i < 3))
        )
        if is_heading:
            current_chapter = text_content

        parsed.append(ParsedParagraph(
            index=i,
            content=text_content,
            chapter=current_chapter,
            is_heading=is_heading,
        ))

    return ParsedBook(
        title=title,
        source="upload",
        paragraphs=parsed,
    )


# ──────────────────────────────────────────────
# 微信读书 Markdown 笔记解析器
# ──────────────────────────────────────────────

def parse_weread_markdown(text: str) -> ParsedBook:
    """
    解析微信读书导出的 Markdown 笔记。
    
    常见格式（weread-toolbox / wereader / Obsidian 插件导出）：
    
    # 书名
    
    ## 元数据
    - 作者：XXX
    - ...
    
    ## 高亮划线 / 划线笔记
    ### 第一章 标题
    - 📌 划线内容
    - 💭 我的想法：...
    
    ## 读书笔记 / 想法
    ### 章节标题
    - 想法内容
    
    也支持更简单的格式：
    ## 章节名
    > 划线内容
    
    想法内容
    """
    lines = text.strip().split("\n")

    title = "未命名"
    author = ""
    annotations: list[ParsedAnnotation] = []
    current_chapter = ""
    current_highlight = ""
    current_style = 0

    i = 0
    while i < len(lines):
        line = lines[i].strip()

        # 书名（# 开头的一级标题）
        if re.match(r'^#\s+', line) and not re.match(r'^##', line):
            title = re.sub(r'^#\s+', '', line).strip()
            # 去掉可能的 emoji
            title = re.sub(r'[\U0001F4DA\U0001F4D6\U0001F4D3\U0001F4D5]', '', title).strip()
            i += 1
            continue

        # 作者
        author_match = re.match(r'^[-*]\s*作者[：:]\s*(.+)', line)
        if author_match:
            author = author_match.group(1).strip()
            i += 1
            continue

        # 章节标题（## 或 ### 开头）
        chapter_match = re.match(r'^#{2,3}\s+(.+)', line)
        if chapter_match:
            ch = chapter_match.group(1).strip()
            # 跳过"元数据"、"高亮划线"等 section 标题
            if not any(kw in ch for kw in ["元数据", "基本信息", "书籍信息"]):
                current_chapter = ch
            i += 1
            continue

        # 划线内容（📌 或 > 引用 或 - 📌 开头）
        highlight_match = (
            re.match(r'^[-*]\s*📌\s*(.+)', line)
            or re.match(r'^>\s*(.+)', line)
            or re.match(r'^[-*]\s*(?:划线|标注)[：:]\s*(.+)', line)
        )
        if highlight_match:
            current_highlight = highlight_match.group(1).strip()
            # 清理尾部的位置标记 ^xxx-xxx
            current_highlight = re.sub(r'\s*\^[\w-]+$', '', current_highlight)
            current_style = 1  # 默认直线

            # 检查下一行是否是对这条划线的想法
            if i + 1 < len(lines):
                next_line = lines[i + 1].strip()
                thought_match = (
                    re.match(r'^[-*]\s*💭\s*(.+)', next_line)
                    or re.match(r'^[-*]\s*(?:想法|笔记|批注)[：:]\s*(.+)', next_line)
                )
                if thought_match:
                    # 有想法的划线
                    annotations.append(ParsedAnnotation(
                        paragraph_index=None,
                        content=thought_match.group(1).strip(),
                        highlight=current_highlight,
                        style=current_style,
                        chapter=current_chapter,
                    ))
                    i += 2
                    continue

            # 没有想法，只记录划线
            annotations.append(ParsedAnnotation(
                paragraph_index=None,
                content="",
                highlight=current_highlight,
                style=current_style,
                chapter=current_chapter,
            ))
            i += 1
            continue

        # 想法/笔记（💭 开头，或在"想法"section 下的普通文本）
        thought_match = (
            re.match(r'^[-*]\s*💭\s*(.+)', line)
            or re.match(r'^[-*]\s*(?:想法|笔记|批注)[：:]\s*(.+)', line)
        )
        if thought_match:
            annotations.append(ParsedAnnotation(
                paragraph_index=None,
                content=thought_match.group(1).strip(),
                highlight="",
                chapter=current_chapter,
            ))
            i += 1
            continue

        # 时间标记行（⏱），跳过
        if line.startswith("⏱") or re.match(r'^[-*]\s*⏱', line):
            i += 1
            continue

        # 普通非空行（可能是想法的续行或独立笔记）
        if line and not line.startswith("---") and not re.match(r'^[-*]\s*$', line):
            # 如果看起来像实质内容（不是 yaml frontmatter、不是空列表项）
            clean = re.sub(r'^[-*]\s*', '', line).strip()
            if clean and len(clean) > 5:
                # 可能是一条独立想法
                # 但要避免把 frontmatter 字段当想法
                if not re.match(r'^[\w]+\s*[：:]', clean):
                    annotations.append(ParsedAnnotation(
                        paragraph_index=None,
                        content=clean,
                        highlight="",
                        chapter=current_chapter,
                    ))

        i += 1

    return ParsedBook(
        title=title,
        author=author,
        source="weread",
        annotations=annotations,
    )


# ──────────────────────────────────────────────
# 工具函数
# ──────────────────────────────────────────────

def parse_weread_native(text: str) -> ParsedBook:
    """
    解析微信读书 App 自带的"复制到剪贴板"格式。

    真实格式（来自用户实测）：
    
    《可爱的垃圾桶（轻经典）》
    
    [意]伊塔洛·卡尔维诺
    16个笔记
    
    可爱的垃圾桶              ← 章节名（无标记，独立短行）
    
    ◆ 划线原文内容...          ← ◆ 是划线标记！不是章节！
    
    ◆ 另一条划线...
    
    💭 我的想法               ← 对上一条划线的想法（可选）
    
    -- 来自微信读书            ← 尾部标记
    """
    lines = text.strip().split("\n")
    title = "未命名"
    author = ""
    annotations: list[ParsedAnnotation] = []
    current_chapter = ""
    header_done = False  # 是否已经解析完头部元信息

    # ── 第一遍：解析头部（书名、作者等） ──
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        # 书名
        title_match = re.match(r'^《(.+?)》', line)
        if title_match:
            title = title_match.group(1)
            i += 1
            continue

        # 遇到第一个 ◆ 说明头部结束
        if line.startswith("◆"):
            break

        # 作者（可能带国籍标记如 [意]、[法]、[美]）
        if not author and not re.match(r'^\d+个笔记', line):
            # 跳过纯数字笔记计数行
            author = re.sub(r'^\[.*?\]', '', line).strip()  # 去掉 [意] 等前缀保留名字
            author_full = line  # 保留完整作者行用于后面跳过
            i += 1
            continue

        # 笔记计数行（如 "16个笔记"），跳过
        if re.match(r'^\d+个笔记', line):
            i += 1
            continue

        # 其他头部行（可能是副标题等），跳过
        i += 1

    # ── 第二遍：解析正文（划线和想法） ──
    # 现在 i 指向第一个 ◆ 或之前的章节名
    last_highlight = ""

    while i < len(lines):
        line = lines[i].strip()

        # 空行跳过
        if not line:
            i += 1
            continue

        # 尾部标记，结束
        if line.startswith("-- 来自微信读书") or line.startswith("—— 来自微信读书"):
            break

        # 划线（◆ 开头）—— 这是核心！
        if line.startswith("◆"):
            highlight_text = line[1:].strip()  # 去掉 ◆ 

            # 可能是多行划线（下一行不以 ◆ 开头且不是空行）
            while i + 1 < len(lines):
                next_line = lines[i + 1].strip()
                if not next_line or next_line.startswith("◆") or next_line.startswith("💭") or next_line.startswith("-- ") or next_line.startswith("—— "):
                    break
                # 检查下一行是不是一个新的章节名（短行，不含句号）
                # 如果是，停止收集
                if len(next_line) < 30 and "。" not in next_line and "，" not in next_line:
                    break
                # 是划线的续行
                highlight_text += next_line
                i += 1

            # 检查后续是否有想法（💭）
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1

            thought = ""
            if j < len(lines):
                thought_line = lines[j].strip()
                thought_match = (
                    re.match(r'^💭\s*(.*)', thought_line)
                    or re.match(r'^(?:想法|笔记)[：:]\s*(.*)', thought_line)
                )
                if thought_match:
                    thought = thought_match.group(1).strip()
                    i = j  # 跳过想法行

            annotations.append(ParsedAnnotation(
                paragraph_index=None,
                content=thought,
                highlight=highlight_text,
                style=1,
                chapter=current_chapter,
            ))
            i += 1
            continue

        # 想法（💭 开头，独立的，不紧跟划线）
        thought_match = re.match(r'^💭\s*(.*)', line)
        if thought_match:
            annotations.append(ParsedAnnotation(
                paragraph_index=None,
                content=thought_match.group(1).strip(),
                highlight="",
                chapter=current_chapter,
            ))
            i += 1
            continue

        # 其他非空行 → 当作章节名
        # 微信读书导出中，章节名是没有任何标记的独立行
        if len(line) < 50 and not re.match(r'^\d+个笔记', line):
            current_chapter = line

        i += 1

    return ParsedBook(
        title=title,
        author=author,
        source="weread",
        annotations=annotations,
    )


def detect_and_parse_weread(text: str) -> ParsedBook:
    """
    自动检测微信读书笔记格式并选择合适的解析器。
    
    支持三种格式：
    1. App 原生复制格式（◆ 和 >> 标记）
    2. Markdown 导出格式（# 和 📌 标记）
    3. 混合/简单格式（尽最大努力解析）
    """
    # 检测是否是 App 原生格式
    has_diamond = "◆" in text
    has_double_quote = ">>" in text[:2000]
    has_book_brackets = bool(re.search(r'《.+?》', text[:500]))

    # 检测是否是 Markdown 格式
    has_heading = bool(re.search(r'^#{1,3}\s', text[:1000], re.MULTILINE))
    has_pin = "📌" in text

    if has_diamond or (has_double_quote and has_book_brackets):
        return parse_weread_native(text)
    elif has_heading or has_pin:
        return parse_weread_markdown(text)
    else:
        # 尝试两种解析，取结果更多的那个
        native = parse_weread_native(text)
        md = parse_weread_markdown(text)
        if len(native.annotations) >= len(md.annotations):
            return native
        return md


def match_annotations_to_paragraphs(
    annotations: list[ParsedAnnotation],
    paragraphs: list[ParsedParagraph],
) -> list[ParsedAnnotation]:
    """
    将微信读书的批注匹配到对应的段落。
    通过划线内容在段落中做模糊匹配。
    """
    for ann in annotations:
        if ann.highlight:
            # 尝试在段落中找到包含划线内容的段落
            highlight_clean = ann.highlight[:50]  # 取前50字做匹配
            best_match = None
            best_score = 0

            for para in paragraphs:
                if highlight_clean in para.content:
                    # 完全包含，最佳匹配
                    best_match = para.index
                    break
                # 模糊匹配：取划线前20字
                short = highlight_clean[:20]
                if short in para.content:
                    score = len(short) / max(len(para.content), 1)
                    if score > best_score:
                        best_score = score
                        best_match = para.index

            ann.paragraph_index = best_match

        elif ann.chapter:
            # 没有划线内容，按章节匹配到该章节的第一个段落
            for para in paragraphs:
                if para.chapter == ann.chapter and not para.is_heading:
                    ann.paragraph_index = para.index
                    break

    return annotations
