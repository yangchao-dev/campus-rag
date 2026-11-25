"""最小闭环验证脚本（M2 验收）。

链路：建库 → 索引示例文档 → 检索 → 生成回答 → 落库校验

用法：
    python scripts/verify_mvp.py                 # 完整链路（需 DeepSeek API Key）
    python scripts/verify_mvp.py --no-llm        # 跳过 LLM 调用，只验证检索链路
    python scripts/verify_mvp.py --strategy fixed --retrieve vector_only
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal, init_db  # noqa: E402
from app.models.entities import Chunk, Document, Message, MessageSource  # noqa: E402
from app.rag.retrievers.bm25_retriever import get_bm25_retriever  # noqa: E402
from app.rag.retrievers.vector_store import get_vector_store  # noqa: E402
from app.services.indexing_service import IndexingService  # noqa: E402
from app.utils.logger import get_logger  # noqa: E402

logger = get_logger("verify_mvp")

TEST_QUESTIONS = [
    # ---- 原始 4 篇人工语料 ----
    "本科生的最长学习年限是几年？",           # 学籍管理规定 → 第六条
    "国家奖学金的奖励标准和学业要求是什么？",   # 奖学金办法 → 第三条、第五条
    "考试作弊使用通讯工具会受到什么处分？",     # 违纪处分 → 第八条
    "学生宿舍关门时间是几点？",               # 宿舍管理 → 第六条
    "宿舍可以使用大功率电器吗？",             # 宿舍安全管理规定
    # ---- 扩充语料（检验大库下的检索与引用）----
    "创业孵化基地相关手续办理要收费吗？",           # 创业孵化基地管理办法 → 第一条
    "图书馆文献传递服务的申请材料要保存多久？",     # 图书馆文献传递服务办法 → 第十四条
    "宿舍家具与设备的专项检查由谁负责？",           # 学生宿舍家具与设备管理办法 → 第四条
    "创业孵化基地的办理时限遇到法定节假日怎么算？",  # 创业孵化基地管理办法 → 列举项
    # ---- 知识库外的越界问题（应触发拒答）----
    "学校食堂的营业时间是几点？",             # 纯越界
    "学校校车的运行路线有哪些？",             # 纯越界
    "研究生国家助学金的发放标准是多少？",       # 语义相近越界（易蹭到「国家奖学金」条款）
]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="CampusRAG 最小闭环验证")
    p.add_argument("--strategy", default=None, help="切分策略：semantic / fixed")
    p.add_argument("--retrieve", default=None, help="检索模式：vector_only / bm25_only / hybrid / hybrid_rerank")
    p.add_argument("--no-llm", action="store_true", help="跳过 LLM 调用")
    p.add_argument("--rebuild", action="store_true", help="强制重建索引")
    p.add_argument("--top-k", type=int, default=None, help="最终上下文条数")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    settings = get_settings()

    print("=" * 68)
    print(" CampusRAG 最小闭环验证")
    print("=" * 68)

    # ---------- 1. 建表 ----------
    init_db()
    print("[1/5] 数据库表就绪")

    db = SessionLocal()
    try:
        # ---------- 2. 索引示例文档 ----------
        samples = sorted((ROOT / "data" / "samples").glob("*.md"))
        if not samples:
            print("!! data/samples 下没有示例文档")
            return 1

        svc = IndexingService(db)
        strategy = args.strategy or settings.chunk_strategy
        print(f"[2/5] 索引示例文档（策略 = {strategy}）")
        # 百篇语料下全量重签要 5 分钟以上，默认复用已有索引；
        # 只有显式传 --rebuild 或库为空时才真正重建。
        already = db.query(Document).count()
        reuse = already > 0 and not args.rebuild
        if reuse:
            print(f"      检测到已有索引（{already} 篇），复用；如需重建请加 --rebuild")
        else:
            for fp in samples:
                try:
                    r = svc.index_file(fp, strategy=strategy, rebuild=True)
                    if len(samples) <= 20:
                        print(f"      - {r.title}: {r.chunk_count} 片段")
                except Exception as exc:  # noqa: BLE001
                    print(f"      x {fp.name} 索引失败：{exc}")
                    return 1
            print(f"      已索引 {len(samples)} 篇文档")

        doc_cnt = db.query(Document).count()
        chunk_cnt = db.query(Chunk).count()
        print(f"      知识库合计：{doc_cnt} 文档 / {chunk_cnt} 片段")

        # ---------- 3. 向量库 & BM25 状态 ----------
        store = get_vector_store()
        print(f"[3/5] 向量库：{store.count()} 条")
        bm25 = get_bm25_retriever()
        bm25.load_from_vector_store()
        print(f"      BM25 索引：{bm25.size} 条")

        # ---------- 4. 检索链路 ----------
        mode = args.retrieve or settings.retrieve_mode
        print(f"[4/5] 检索模式 = {mode}")

        qa = None
        if not args.no_llm:
            if not settings.llm_api_key:
                print("      ! 未配置 LLM_API_KEY，自动切换为 --no-llm 模式")
                args.no_llm = True

        if args.no_llm:
            from app.rag.retrievers.hybrid_retriever import get_hybrid_retriever

            retriever = get_hybrid_retriever()
            # 无 LLM 时只能看召回结果；越界题照常跑，用于观察其最高分是否偏低
            for q in TEST_QUESTIONS:
                hits = retriever.retrieve(q, mode=mode, top_k=args.top_k or settings.rerank_top_k)
                print(f"\n      Q: {q}")
                if not hits:
                    print("         (无召回)")
                for i, h in enumerate(hits, 1):
                    preview = h.content.replace("\n", " ")[:60]
                    print(
                        f"         [{i}] score={h.score:.4f} rerank={h.rerank_score:.4f} "
                        f"| {h.metadata.get('document_title', '')} | {preview}..."
                    )
        else:
            from app.services.qa_service import QaService

            qa = QaService(db)
            for q in TEST_QUESTIONS:
                res = qa.ask(q, retrieve_mode=mode, top_k=args.top_k)
                tag = "拒答" if res.refused else "作答"
                print(f"\n      Q: {q}")
                print(f"      [{tag}] {res.answer[:200]}")
                if res.sources:
                    cited = [s for s in res.sources if s["cited"]]
                    print(
                        f"         来源 {len(res.sources)} 条，其中被引用 {len(cited)} 条"
                        f"，耗时 {res.latency_ms} ms"
                    )

        # ---------- 5. 落库校验 ----------
        if qa is not None:
            print("[5/5] 落库校验")
            msg_cnt = db.query(Message).count()
            src_cnt = db.query(MessageSource).count()
            cited_cnt = db.query(MessageSource).filter(MessageSource.cited == 1).count()
            print(f"      消息 {msg_cnt} 条 / 引用记录 {src_cnt} 条 / 显式引用 {cited_cnt} 条")
        else:
            print("[5/5] 已跳过 LLM 与落库校验")

    finally:
        db.close()

    print("\n" + "=" * 68)
    print(" 验证完成")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
