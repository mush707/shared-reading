# 共读 — Shared Reading Backend

和 Claude 一起读书的后端服务。

## 快速开始

```bash
# 1. 安装依赖
pip install fastapi uvicorn aiosqlite python-multipart

# 2. 启动服务
cd shared-reading-backend
python -m uvicorn app.main:app --reload --port 8888

# 3. 打开 API 文档
open http://localhost:8888/docs
```

## 功能

- 📚 上传 TXT/EPUB 书籍，自动分段分页
- 📝 导入微信读书的 Markdown 笔记（划线 + 想法）
- 💬 批注系统：你的粉色气泡 + Claude 的蓝色气泡
- 🔌 为第二期 MCP Server 预留接口

## 数据结构

```
books/          — 书籍元数据
paragraphs/     — 按段落切分的正文
annotations/    — 批注（用户 + Claude）
```

## 导入微信读书笔记

从 weread-toolbox 或其他工具导出的 Markdown 文件，放到任意位置，然后：

```bash
curl -X POST http://localhost:8888/api/import/weread \
  -F "file=@你的笔记.md"
```

或者直接在 API 文档页面上传。
