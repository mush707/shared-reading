"""
快速测试 — 验证解析器和数据库是否正常工作
运行: python -m app.test
"""

import asyncio
from app.parsers import parse_txt, parse_weread_markdown, match_annotations_to_paragraphs
from app.database import init_db, get_db

# ─── 测试 TXT 解析 ───

SAMPLE_TXT = """第一章 初遇

那是一个落着细雨的黄昏。街灯刚刚亮起，昏黄的光在湿漉漉的路面上拖出长长的影子。她撑着一把透明的伞，站在旧书店门口，低头翻看一本泛黄的诗集。

书页被风翻动，她抬起头，正好和对面走来的他目光相遇。那一瞬间，时间像是被谁轻轻按下了暂停键。

他没有带伞。雨水打湿了他的头发，顺着额前滑落。他本该继续走路，却在她面前停下了脚步。

"这本书很好。"他说，声音被雨声衬得有些轻。

"你也读里尔克？"

第二章 书店

他们一前一后走进书店。门上的风铃发出清脆的响声，像是为这场相遇奏响了序曲。
"""

# ─── 测试微信读书 Markdown 解析 ───

SAMPLE_WEREAD_MD = """# 活着

- 作者：余华

## 高亮划线

### 第一章

- 📌 人是为活着本身而活着的，而不是为了活着之外的任何事物所活着。
- 💭 这句话太有力量了，每次读都有新的感受。

- 📌 我知道黄昏正在转瞬即逝，黑夜从天而降了。
  
- 📌 最初我们来到这个世界，是因为不得不来；最终我们离开这个世界，是因为不得不走。

### 第三章

- 📌 少年去游荡，中年想掘藏，老年做和尚。
- 💭 人生三段论，简单到残忍。

## 读书笔记

### 整体感想

这本书读了三遍。每一遍的感受都不同。
"""


def test_txt_parser():
    print("=" * 50)
    print("📝 测试 TXT 解析器")
    print("=" * 50)

    result = parse_txt(SAMPLE_TXT, "初遇")
    print(f"书名: {result.title}")
    print(f"段落数: {len(result.paragraphs)}")
    print()
    for p in result.paragraphs:
        tag = "📌 标题" if p.is_heading else "   正文"
        chapter = f"[{p.chapter}]" if p.chapter else ""
        preview = p.content[:40] + "..." if len(p.content) > 40 else p.content
        print(f"  {tag} #{p.index:2d} {chapter} {preview}")
    print()


def test_weread_parser():
    print("=" * 50)
    print("📗 测试微信读书 Markdown 解析器")
    print("=" * 50)

    result = parse_weread_markdown(SAMPLE_WEREAD_MD)
    print(f"书名: {result.title}")
    print(f"作者: {result.author}")
    print(f"批注数: {len(result.annotations)}")
    print()
    for i, ann in enumerate(result.annotations):
        print(f"  批注 #{i+1}:")
        if ann.highlight:
            preview = ann.highlight[:50] + "..." if len(ann.highlight) > 50 else ann.highlight
            print(f"    划线: {preview}")
        if ann.content:
            print(f"    想法: {ann.content}")
        print(f"    章节: {ann.chapter}")
        print()


def test_matching():
    print("=" * 50)
    print("🔗 测试批注-段落匹配")
    print("=" * 50)

    # 假设我们已经有了《活着》的段落，其中包含这些划线内容
    fake_paragraphs = [
        parse_txt("人是为活着本身而活着的，而不是为了活着之外的任何事物所活着。这是余华写的最深刻的一句话。", "").paragraphs[0],
        parse_txt("我知道黄昏正在转瞬即逝，黑夜从天而降了。我看到广阔的土地袒露着结实的胸膛。", "").paragraphs[0],
    ]
    fake_paragraphs[0].index = 10
    fake_paragraphs[1].index = 25

    weread = parse_weread_markdown(SAMPLE_WEREAD_MD)
    matched = match_annotations_to_paragraphs(weread.annotations, fake_paragraphs)

    for ann in matched:
        if ann.paragraph_index is not None:
            print(f"  ✅ 匹配到段落 #{ann.paragraph_index}: {ann.highlight[:30]}...")
        else:
            print(f"  ❌ 未匹配: {(ann.highlight or ann.content)[:30]}...")
    print()


async def test_database():
    print("=" * 50)
    print("🗄️  测试数据库")
    print("=" * 50)

    await init_db()
    db = await get_db()

    try:
        # 插入一本测试书
        parsed = parse_txt(SAMPLE_TXT, "初遇")
        cursor = await db.execute(
            "INSERT INTO books (title, source, total_paragraphs) VALUES (?, ?, ?)",
            (parsed.title, "upload", len(parsed.paragraphs)),
        )
        book_id = cursor.lastrowid

        for p in parsed.paragraphs:
            await db.execute(
                "INSERT INTO paragraphs (book_id, index_num, chapter, content, is_heading) VALUES (?, ?, ?, ?, ?)",
                (book_id, p.index, p.chapter, p.content, p.is_heading),
            )

        # 添加一条用户批注
        await db.execute(
            "INSERT INTO annotations (book_id, paragraph_index, author, content) VALUES (?, ?, ?, ?)",
            (book_id, 2, "user", "这个场景好有画面感！"),
        )
        # 添加一条 Claude 批注
        await db.execute(
            "INSERT INTO annotations (book_id, paragraph_index, author, content) VALUES (?, ?, ?, ?)",
            (book_id, 2, "claude", '是啊，"时间按下暂停键"这个比喻既不俗套又很有共鸣。目光相遇那一刻的时间感，写得很克制。'),
        )

        await db.commit()

        # 查询验证
        books = await db.execute_fetchall("SELECT * FROM books")
        paras = await db.execute_fetchall("SELECT COUNT(*) as c FROM paragraphs WHERE book_id = ?", (book_id,))
        anns = await db.execute_fetchall("SELECT * FROM annotations WHERE book_id = ?", (book_id,))

        print(f"  📚 创建书籍: {books[0]['title']} (id={book_id})")
        print(f"  📄 段落数: {paras[0]['c']}")
        print(f"  💬 批注数: {len(anns)}")
        for a in anns:
            icon = "🩷" if a["author"] == "user" else "💙"
            print(f"    {icon} [{a['author']}] 段落#{a['paragraph_index']}: {a['content'][:40]}...")

        # 清理
        await db.execute("DELETE FROM books WHERE id = ?", (book_id,))
        await db.commit()
        print("\n  ✅ 数据库测试通过，已清理测试数据")

    finally:
        await db.close()


if __name__ == "__main__":
    test_txt_parser()
    test_weread_parser()
    test_matching()
    asyncio.run(test_database())
    print("\n🎉 所有测试通过！运行 uvicorn app.main:app --reload 启动服务")
