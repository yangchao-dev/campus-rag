"""全局配置模块。

所有配置项从 .env 文件读取，通过 Settings 单例访问。
设计要点：把切分、检索、融合等参数暴露为配置项，是因为这些参数
是对比实验的自变量，实验时需要在不改代码的前提下调整。
"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录（本文件位于 <root>/app/core/config.py）
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# ---------------------------------------------------------------------------
# 强制 HuggingFace 离线模式（必须在导入 torch / sentence_transformers 之前生效）
#
# 背景：SentenceTransformer 初始化时会访问 huggingface.co 检查模型是否有更新。
# 网络受限时这个请求不会快速失败，而是长时间挂起——表现为进程 CPU 占用为 0、
# 日志停在「解析文档完成」之后，看起来像卡死。
# 本项目所用模型（bge-m3 / bge-reranker-base）已完整缓存到本地，
# 因此直接关闭联网检查，让加载走纯本地路径。
# ---------------------------------------------------------------------------
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


class Settings(BaseSettings):
    """应用配置。字段名与 .env 中的键一一对应（大小写不敏感）。"""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---------- 大模型 API（DeepSeek V4-Flash）----------
    # 注意：deepseek-chat / deepseek-reasoner 已于 2026-07-24 停止使用，
    #      现役模型名为 deepseek-v4-flash / deepseek-v4-pro。
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-v4-flash"
    llm_temperature: float = 0.1
    llm_max_tokens: int = 1024
    llm_timeout: int = 60
    # 思考模式：问答场景关闭（更快更省，且降低引用幻觉）
    llm_thinking: bool = False

    # ---------- 嵌入模型 ----------
    embedding_model: str = "BAAI/bge-m3"
    embedding_device: str = "cpu"
    embedding_dim: int = 1024
    embedding_batch_size: int = 16

    # ---------- 重排序 ----------
    rerank_enabled: bool = True
    rerank_model: str = "BAAI/bge-reranker-base"
    rerank_device: str = "cpu"

    # ---------- 切分参数 ----------
    chunk_max_size: int = 800
    chunk_min_size: int = 100
    chunk_overlap: int = 50
    chunk_sim_threshold: float = 0.65
    chunk_strategy: str = "semantic"
    chunk_enable_semantic_fallback: bool = True

    # ---------- 检索参数 ----------
    retrieve_top_n: int = 20
    fusion_top_n: int = 10
    fusion_alpha: float = 0.5
    rerank_top_k: int = 3
    refuse_threshold: float = 0.72
    retrieve_mode: str = "hybrid_rerank"

    # ---------- 应用 ----------
    app_name: str = "CampusRAG"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    app_debug: bool = True
    log_level: str = "INFO"
    jwt_secret_key: str = "change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120

    # ---------- 存储路径 ----------
    sqlite_path: str = "data/campus_rag.db"
    chroma_path: str = "data/chroma"
    upload_path: str = "data/uploads"
    vector_backend: str = "auto"

    # ---------- 派生属性（自动解析为绝对路径）----------
    @property
    def sqlite_abs_path(self) -> Path:
        p = PROJECT_ROOT / self.sqlite_path
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def chroma_abs_path(self) -> Path:
        p = PROJECT_ROOT / self.chroma_path
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def upload_abs_path(self) -> Path:
        p = PROJECT_ROOT / self.upload_path
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def data_dir(self) -> Path:
        p = PROJECT_ROOT / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def sqlite_url(self) -> str:
        return f"sqlite:///{self.sqlite_abs_path.as_posix()}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取配置单例。使用 lru_cache 保证全局只初始化一次。"""
    return Settings()


settings = get_settings()
