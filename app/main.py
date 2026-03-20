"""
共读系统 — API 服务
FastAPI + SQLite，为前端阅读器和未来的 MCP Server 提供数据接口
"""

from fastapi import FastAPI, UploadFile, File, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
import pathlib

from .database import init_db, get_db
from .parsers import (
    parse_txt,
    detect_and_parse_weread,
    match_annotations_to_paragraphs,
    ParsedParagraph,
)


# ──────────────────────────────────────────────
# 启动
# ──────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield

app = FastAPI(
    title="共读 API",
    description="和 Claude 一起读书 — 后端服务",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 开发阶段允许所有来源
    allow_methods=["*"],
    allow_headers=["*"],
)


# ──────────────────────────────────────────────
# 数据模型（请求/响应）
# ──────────────────────────────────────────────

class AnnotationCreate(BaseModel):
    paragraph_index: int
    content: str
    author: str = "user"        # "user" | "claude"
    highlight: str = ""

class AnnotationResponse(BaseModel):
    id: int
    book_id: int
    paragraph_index: int
    author: str
    content: str
    highlight: str
    style: int
    created_at: str

class BookResponse(BaseModel):
    id: int
    title: str
    author: str
    source: str
    total_paragraphs: int
    annotation_count: int = 0
    last_read_page: int = 0
    created_at: str

class ParagraphResponse(BaseModel):
    index: int
    content: str
    chapter: str
    is_heading: bool
    annotations: list[AnnotationResponse] = []

class PageResponse(BaseModel):
    book_id: int
    page: int
    total_pages: int
    paragraphs_per_page: int
    paragraphs: list[ParagraphResponse]

class ReadingProgressUpdate(BaseModel):
    current_page: int
    paragraphs_per_page: int = 6


# ──────────────────────────────────────────────
# 📚 书籍 API
# ──────────────────────────────────────────────

@app.get("/api/books", response_model=list[BookResponse], tags=["书籍"])
async def list_books():
    """获取所有书籍列表"""
    db = await get_db()
    try:
        rows = await db.execute_fetchall("""
            SELECT b.*,
                   COALESCE(ac.cnt, 0) as annotation_count,
                   COALESCE(rp.current_page, 0) as last_read_page
            FROM books b
            LEFT JOIN (SELECT book_id, COUNT(*) as cnt FROM annotations GROUP BY book_id) ac
                ON b.id = ac.book_id
            LEFT JOIN reading_progress rp ON b.id = rp.book_id
            ORDER BY b.updated_at DESC
        """)
        return [BookResponse(
            id=r["id"], title=r["title"], author=r["author"],
            source=r["source"], total_paragraphs=r["total_paragraphs"],
            annotation_count=r["annotation_count"],
            last_read_page=r["last_read_page"],
            created_at=r["created_at"],
        ) for r in rows]
    finally:
        await db.close()


@app.get("/api/books/{book_id}", response_model=BookResponse, tags=["书籍"])
async def get_book(book_id: int):
    """获取单本书详情"""
    db = await get_db()
    try:
        row = await db.execute_fetchall(
            "SELECT * FROM books WHERE id = ?", (book_id,)
        )
        if not row:
            raise HTTPException(404, "书籍不存在")
        r = row[0]
        # 计算批注数
        cnt = await db.execute_fetchall(
            "SELECT COUNT(*) as c FROM annotations WHERE book_id = ?", (book_id,)
        )
        return BookResponse(
            id=r["id"], title=r["title"], author=r["author"],
            source=r["source"], total_paragraphs=r["total_paragraphs"],
            annotation_count=cnt[0]["c"],
            created_at=r["created_at"],
        )
    finally:
        await db.close()


@app.delete("/api/books/{book_id}", tags=["书籍"])
async def delete_book(book_id: int):
    """删除一本书及其所有数据"""
    db = await get_db()
    try:
        await db.execute("DELETE FROM books WHERE id = ?", (book_id,))
        await db.commit()
        return {"ok": True}
    finally:
        await db.close()


# ──────────────────────────────────────────────
# 📖 阅读（分页段落）API
# ──────────────────────────────────────────────

@app.get("/api/books/{book_id}/page", response_model=PageResponse, tags=["阅读"])
async def get_page(
    book_id: int,
    page: int = Query(0, ge=0),
    per_page: int = Query(6, ge=1, le=20),
):
    """
    获取某一页的段落（带该页所有批注）
    
    这个接口同时给前端阅读器和未来的 MCP Server 用。
    Claude 调用时可以说：get_page(book_id=1, page=3)
    """
    db = await get_db()
    try:
        # 检查书是否存在
        book = await db.execute_fetchall(
            "SELECT * FROM books WHERE id = ?", (book_id,)
        )
        if not book:
            raise HTTPException(404, "书籍不存在")

        total = book[0]["total_paragraphs"]
        total_pages = max(1, -(-total // per_page))  # 向上取整

        if page >= total_pages:
            page = total_pages - 1

        offset = page * per_page

        # 获取段落
        paras = await db.execute_fetchall("""
            SELECT * FROM paragraphs
            WHERE book_id = ? AND index_num >= ? AND index_num < ?
            ORDER BY index_num
        """, (book_id, offset, offset + per_page))

        # 获取这些段落的批注
        indices = [p["index_num"] for p in paras]
        if indices:
            placeholders = ",".join("?" * len(indices))
            anns = await db.execute_fetchall(f"""
                SELECT * FROM annotations
                WHERE book_id = ? AND paragraph_index IN ({placeholders})
                ORDER BY created_at
            """, (book_id, *indices))
        else:
            anns = []

        # 组装
        ann_map: dict[int, list] = {}
        for a in anns:
            idx = a["paragraph_index"]
            if idx not in ann_map:
                ann_map[idx] = []
            ann_map[idx].append(AnnotationResponse(
                id=a["id"], book_id=a["book_id"],
                paragraph_index=a["paragraph_index"],
                author=a["author"], content=a["content"],
                highlight=a["highlight"], style=a["style"],
                created_at=a["created_at"],
            ))

        return PageResponse(
            book_id=book_id,
            page=page,
            total_pages=total_pages,
            paragraphs_per_page=per_page,
            paragraphs=[ParagraphResponse(
                index=p["index_num"],
                content=p["content"],
                chapter=p["chapter"],
                is_heading=bool(p["is_heading"]),
                annotations=ann_map.get(p["index_num"], []),
            ) for p in paras],
        )
    finally:
        await db.close()


# ──────────────────────────────────────────────
# 💬 批注 API
# ──────────────────────────────────────────────

@app.get("/api/books/{book_id}/annotations", tags=["批注"])
async def list_annotations(
    book_id: int,
    author: Optional[str] = None,
    paragraph_index: Optional[int] = None,
):
    """
    获取批注列表，可按作者和段落筛选。
    
    MCP Server 会调用：
    - list_annotations(book_id=1, author="user")  → 看你写了什么
    - list_annotations(book_id=1, paragraph_index=5) → 看某段的所有讨论
    """
    db = await get_db()
    try:
        query = "SELECT * FROM annotations WHERE book_id = ?"
        params: list = [book_id]

        if author:
            query += " AND author = ?"
            params.append(author)
        if paragraph_index is not None:
            query += " AND paragraph_index = ?"
            params.append(paragraph_index)

        query += " ORDER BY created_at"
        rows = await db.execute_fetchall(query, params)
        return [AnnotationResponse(
            id=r["id"], book_id=r["book_id"],
            paragraph_index=r["paragraph_index"],
            author=r["author"], content=r["content"],
            highlight=r["highlight"], style=r["style"],
            created_at=r["created_at"],
        ) for r in rows]
    finally:
        await db.close()


@app.post("/api/books/{book_id}/annotations", tags=["批注"])
async def create_annotation(book_id: int, body: AnnotationCreate):
    """
    创建一条批注。
    
    前端调用：author="user"（粉色气泡）
    MCP/Claude 调用：author="claude"（蓝色气泡）
    """
    db = await get_db()
    try:
        # 找到对应的 paragraph_id
        para = await db.execute_fetchall(
            "SELECT id FROM paragraphs WHERE book_id = ? AND index_num = ?",
            (book_id, body.paragraph_index),
        )
        para_id = para[0]["id"] if para else None

        cursor = await db.execute("""
            INSERT INTO annotations (book_id, paragraph_id, paragraph_index, author, content, highlight)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (book_id, para_id, body.paragraph_index, body.author, body.content, body.highlight))
        await db.commit()

        return {"id": cursor.lastrowid, "ok": True}
    finally:
        await db.close()


@app.delete("/api/annotations/{annotation_id}", tags=["批注"])
async def delete_annotation(annotation_id: int):
    """删除一条批注"""
    db = await get_db()
    try:
        await db.execute("DELETE FROM annotations WHERE id = ?", (annotation_id,))
        await db.commit()
        return {"ok": True}
    finally:
        await db.close()


# ──────────────────────────────────────────────
# 📊 阅读进度 API
# ──────────────────────────────────────────────

@app.put("/api/books/{book_id}/progress", tags=["进度"])
async def update_progress(book_id: int, body: ReadingProgressUpdate):
    """更新阅读进度（翻页时调用）"""
    db = await get_db()
    try:
        await db.execute("""
            INSERT INTO reading_progress (book_id, current_page, paragraphs_per_page, last_read_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(book_id) DO UPDATE SET
                current_page = excluded.current_page,
                paragraphs_per_page = excluded.paragraphs_per_page,
                last_read_at = excluded.last_read_at
        """, (book_id, body.current_page, body.paragraphs_per_page, datetime.now().isoformat()))
        await db.commit()
        return {"ok": True}
    finally:
        await db.close()


@app.get("/api/books/{book_id}/progress", tags=["进度"])
async def get_progress(book_id: int):
    """获取阅读进度"""
    db = await get_db()
    try:
        rows = await db.execute_fetchall(
            "SELECT * FROM reading_progress WHERE book_id = ?", (book_id,)
        )
        if not rows:
            return {"book_id": book_id, "current_page": 0, "paragraphs_per_page": 6}
        r = rows[0]
        return {
            "book_id": book_id,
            "current_page": r["current_page"],
            "paragraphs_per_page": r["paragraphs_per_page"],
            "last_read_at": r["last_read_at"],
        }
    finally:
        await db.close()


# ──────────────────────────────────────────────
# 📥 导入 API
# ──────────────────────────────────────────────

@app.post("/api/import/txt", tags=["导入"])
async def import_txt(
    file: UploadFile = File(...),
    title: Optional[str] = None,
):
    """
    上传 TXT 文件，自动分段存储。
    
    文件会按空行分段，短行自动识别为章节标题。
    """
    content = await file.read()
    text = content.decode("utf-8", errors="ignore")

    book_title = title or file.filename.rsplit(".", 1)[0] if file.filename else "未命名"
    parsed = parse_txt(text, book_title)

    db = await get_db()
    try:
        # 创建书籍
        cursor = await db.execute(
            "INSERT INTO books (title, author, source, total_paragraphs) VALUES (?, ?, ?, ?)",
            (parsed.title, parsed.author, "upload", len(parsed.paragraphs)),
        )
        book_id = cursor.lastrowid

        # 插入段落
        for p in parsed.paragraphs:
            await db.execute(
                "INSERT INTO paragraphs (book_id, index_num, chapter, content, is_heading) VALUES (?, ?, ?, ?, ?)",
                (book_id, p.index, p.chapter, p.content, p.is_heading),
            )

        await db.commit()
        return {
            "ok": True,
            "book_id": book_id,
            "title": parsed.title,
            "total_paragraphs": len(parsed.paragraphs),
        }
    finally:
        await db.close()


@app.post("/api/import/weread", tags=["导入"])
async def import_weread_notes(
    file: UploadFile = File(...),
    book_id: Optional[int] = None,
):
    """
    导入微信读书笔记（Markdown 格式）。
    
    支持 weread-toolbox、wereader、Obsidian Weread 插件等导出的格式。
    
    两种用法：
    1. 单独导入笔记：创建一本只有批注的书
    2. 关联到已有书籍：传入 book_id，将批注匹配到对应段落
    """
    content = await file.read()
    text = content.decode("utf-8", errors="ignore")

    parsed = detect_and_parse_weread(text)

    db = await get_db()
    try:
        if book_id:
            # 关联到已有书籍 — 匹配批注到段落
            paras = await db.execute_fetchall(
                "SELECT index_num, content, chapter, is_heading FROM paragraphs WHERE book_id = ? ORDER BY index_num",
                (book_id,),
            )
            para_list = [ParsedParagraph(
                index=p["index_num"], content=p["content"],
                chapter=p["chapter"], is_heading=bool(p["is_heading"]),
            ) for p in paras]

            matched = match_annotations_to_paragraphs(parsed.annotations, para_list)
        else:
            # 创建新书 — 把每条划线作为一个"段落"展示
            # 这样即使没有完整正文，也能看到划线内容并讨论
            para_count = 0
            para_index_map = {}  # highlight -> paragraph index

            # 先统计有多少条划线（作为段落）
            highlights = [a for a in parsed.annotations if a.highlight]
            para_count = len(highlights)

            cursor = await db.execute(
                "INSERT INTO books (title, author, source, total_paragraphs) VALUES (?, ?, ?, ?)",
                (parsed.title, parsed.author, "weread", para_count),
            )
            book_id = cursor.lastrowid

            # 为每条划线创建一个段落
            current_chapter = ""
            for idx, ann in enumerate(highlights):
                if ann.chapter:
                    current_chapter = ann.chapter
                # 如果章节变了，先插一个标题段落
                await db.execute(
                    "INSERT INTO paragraphs (book_id, index_num, chapter, content, is_heading) VALUES (?, ?, ?, ?, ?)",
                    (book_id, idx, current_chapter, ann.highlight, False),
                )
                para_index_map[id(ann)] = idx

            # 更新真实段落数
            if para_count > 0:
                await db.execute(
                    "UPDATE books SET total_paragraphs = ? WHERE id = ?",
                    (para_count, book_id),
                )

            # 给每条批注设置对应的段落索引
            for ann in parsed.annotations:
                if ann.highlight and id(ann) in para_index_map:
                    ann.paragraph_index = para_index_map[id(ann)]
                elif not ann.highlight and ann.content:
                    # 独立想法（没有划线），挂到最近的段落
                    pass

            matched = parsed.annotations

        # 插入批注 — 只存用户的想法，划线内容已经是段落本身了
        imported_count = 0
        for ann in matched:
            if ann.content:  # 只有写了想法才创建批注
                await db.execute("""
                    INSERT INTO annotations
                    (book_id, paragraph_index, author, content, highlight, style)
                    VALUES (?, ?, 'user', ?, '', ?)
                """, (
                    book_id,
                    ann.paragraph_index,
                    ann.content,
                    ann.style,
                ))
                imported_count += 1

        await db.commit()
        return {
            "ok": True,
            "book_id": book_id,
            "title": parsed.title,
            "author": parsed.author,
            "imported_annotations": imported_count,
            "total_annotations_found": len(parsed.annotations),
        }
    finally:
        await db.close()


# ──────────────────────────────────────────────
# 🔌 MCP 预留接口（第二期实现）
# ──────────────────────────────────────────────

@app.get("/api/mcp/status", tags=["MCP（预留）"])
async def mcp_status():
    """
    MCP Server 状态检查。
    第二期会实现完整的 MCP 协议，届时 Claude 通过这些接口：
    
    - list_books → 知道你在读什么
    - get_page → 看到当前页的内容
    - get_annotations → 读到你的粉色批注
    - add_annotation → 写入蓝色气泡回应
    - get_reading_progress → 知道你读到哪了
    """
    db = await get_db()
    try:
        books = await db.execute_fetchall("SELECT COUNT(*) as c FROM books")
        anns = await db.execute_fetchall("SELECT COUNT(*) as c FROM annotations")
        return {
            "status": "ready",
            "mcp_version": "not_implemented_yet",
            "data_summary": {
                "total_books": books[0]["c"],
                "total_annotations": anns[0]["c"],
            },
            "available_tools_preview": [
                "list_books",
                "get_page",
                "get_annotations",
                "add_annotation",
                "get_reading_progress",
            ],
        }
    finally:
        await db.close()


# ──────────────────────────────────────────────
# 🌐 前端页面
# ──────────────────────────────────────────────

STATIC_DIR = pathlib.Path(__file__).parent.parent / "static"

@app.get("/", tags=["前端"])
async def serve_frontend():
    """打开共读阅读器"""
    index = STATIC_DIR / "index.html"
    if not index.exists():
        return {"message": "前端文件不存在，请确认 static/index.html 已创建"}
    return FileResponse(index, media_type="text/html")
