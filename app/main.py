"""FastAPI 应用入口。

启动：
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
或：
    python -m app.main
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth, chat, kb
from app.core.config import get_settings
from app.core.database import init_db
from app.utils.logger import get_logger

settings = get_settings()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """启动时建表并预热 BM25 索引。"""
    logger.info("{} 启动中…", settings.app_name)
    init_db()

    # BM25 索引预热：失败不影响服务启动（向量库可能为空）
    try:
        from app.rag.retrievers.bm25_retriever import get_bm25_retriever

        get_bm25_retriever().load_from_vector_store()
    except Exception as exc:  # noqa: BLE001
        logger.warning("BM25 索引预热跳过：{}", exc)

    logger.info("服务就绪：http://{}:{}", settings.app_host, settings.app_port)
    yield
    logger.info("{} 已停止", settings.app_name)


app = FastAPI(
    title="CampusRAG 校园知识问答系统",
    description="基于 RAG 的校园规章知识问答，支持引用溯源与阈值拒答",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,  # 使用本地静态资源的自定义 /docs（见下方）
    redoc_url=None,
)

_STATIC_DIR = Path(__file__).resolve().parent / "static"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(kb.router)
app.include_router(chat.router)

app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/", tags=["系统"], include_in_schema=False)
def index():
    """中文问答首页（无需联网加载外部资源）。"""
    return FileResponse(_STATIC_DIR / "index.html")


_DOCS_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <title>CampusRAG API 文档</title>
  <link rel="stylesheet" href="/static/swagger-ui.css">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="/static/swagger-ui-bundle.js"></script>
  <script>
    window.onload = () => {
      window.ui = SwaggerUIBundle({
        url: "/openapi.json",
        dom_id: "#swagger-ui",
        docExpansion: "none",
        persistAuthorization: true,
      });
    };
  </script>
</body>
</html>"""


@app.get("/docs-cn", tags=["系统"], include_in_schema=False)
def docs_cn_page():
    """接口文档中文版（纯静态中文说明，无外网依赖）。"""
    return FileResponse(_STATIC_DIR / "api-docs-cn.html")


@app.get("/docs", tags=["系统"], include_in_schema=False)
def docs_page():
    """接口文档页（swagger-ui 从本地 /static 加载，无外网依赖）。"""
    return HTMLResponse(_DOCS_HTML)


@app.get("/", tags=["系统"])
def root() -> dict:
    return {
        "app": settings.app_name,
        "version": "0.1.0",
        "docs": "/docs",
        "chunk_strategy": settings.chunk_strategy,
        "retrieve_mode": settings.retrieve_mode,
        "fusion_alpha": settings.fusion_alpha,
        "refuse_threshold": settings.refuse_threshold,
    }


@app.get("/health", tags=["系统"])
def health() -> dict:
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.app_debug,
    )
