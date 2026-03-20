"""
共读系统 — 数据库层
使用 SQLite + aiosqlite，轻量易部署
"""

import aiosqlite
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "shared_reading.db")

SCHEMA = """
-- 书籍表
CREATE TABLE IF NOT EXISTS books (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    author      TEXT DEFAULT '',
    cover_url   TEXT DEFAULT '',
    source      TEXT DEFAULT 'upload',   -- 'upload' | 'weread' | 'epub'
    weread_id   TEXT DEFAULT '',          -- 微信读书的 bookId，方便后续同步
    total_paragraphs INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT (datetime('now')),
    updated_at  TEXT DEFAULT (datetime('now'))
);

-- 段落表（正文按段落切分存储）
CREATE TABLE IF NOT EXISTS paragraphs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id     INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    index_num   INTEGER NOT NULL,         -- 段落序号（从 0 开始）
    chapter     TEXT DEFAULT '',           -- 所属章节名
    content     TEXT NOT NULL,
    is_heading  BOOLEAN DEFAULT 0,        -- 是否是标题行
    UNIQUE(book_id, index_num)
);

-- 批注表（你和 Claude 共用）
CREATE TABLE IF NOT EXISTS annotations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id     INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    paragraph_id INTEGER REFERENCES paragraphs(id) ON DELETE CASCADE,
    paragraph_index INTEGER,              -- 段落序号（冗余，方便查询）
    author      TEXT NOT NULL DEFAULT 'user',  -- 'user' | 'claude'
    content     TEXT NOT NULL,
    highlight   TEXT DEFAULT '',           -- 原文划线内容（微信读书导入时用）
    style       INTEGER DEFAULT 0,        -- 划线样式：0=无 1=直线 2=波浪 3=马克笔
    created_at  TEXT DEFAULT (datetime('now'))
);

-- 阅读进度表
CREATE TABLE IF NOT EXISTS reading_progress (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id     INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    current_page INTEGER DEFAULT 0,
    paragraphs_per_page INTEGER DEFAULT 6,
    last_read_at TEXT DEFAULT (datetime('now')),
    UNIQUE(book_id)
);

-- 索引
CREATE INDEX IF NOT EXISTS idx_paragraphs_book ON paragraphs(book_id, index_num);
CREATE INDEX IF NOT EXISTS idx_annotations_book ON annotations(book_id, paragraph_index);
CREATE INDEX IF NOT EXISTS idx_annotations_author ON annotations(author);
"""


async def get_db() -> aiosqlite.Connection:
    """获取数据库连接"""
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    return db


async def init_db():
    """初始化数据库表"""
    db = await get_db()
    try:
        await db.executescript(SCHEMA)
        await db.commit()
        print(f"✅ 数据库初始化完成: {DB_PATH}")
    finally:
        await db.close()
