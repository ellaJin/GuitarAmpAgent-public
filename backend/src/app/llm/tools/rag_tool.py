# app/llm/tools/rag_tool.py
from app.dao import rag_dao
from app.db import get_db_con
from app.llm.customize_class.QWen_embeddings import QWenEmbeddings

embeddings = QWenEmbeddings()

# Distance threshold: cosine distance, smaller = more similar.
# From our eval logs: useful results were about 0.15-0.45,
# and results for things NOT in the manual (e.g. Bluetooth) were about 0.56-0.60.
# Results farther than this are not given to the AI, so it is less likely to
# build an answer from unrelated text. Change this number and re-run the eval to compare.
MAX_DISTANCE = 0.6

def search_local_docs_logic(query: str, user_id: str, kb_source_id: str, device_model_id: str = None) -> str:
    """
    工具逻辑层：将文本转向量，并在指定 kb_source 内检索 chunks
    """
    # （可选但强烈建议）简单日志，方便你确认确实定向到某个设备
    print("[rag] query =", query)
    print("[rag] user_id =", user_id, "kb_source_id =", kb_source_id, "device_model_id =", device_model_id)

    # 1) 文本 -> 向量
    query_vec = embeddings.embed_query(query)
    vec_str = "[" + ",".join(map(str, query_vec)) + "]"

    # 2) 调 DAO：按 kb_source_id 过滤
    try:
        with get_db_con() as conn:
            rows = rag_dao.query_chunks_by_vector(
                conn, kb_source_id, vec_str, user_query=query,
                device_model_id=device_model_id, user_id=user_id,  # search all manuals of the device
            )
            print("[rag] hits =", len(rows))
            for i, r in enumerate(rows[:6]):
                # r = (content, dist, document_id)
                print(f"[rag] #{i} dist={r[1]:.4f} doc={r[2]}")

            # Drop results that are too far from the question
            close_rows = [r for r in rows if r[1] is not None and r[1] <= MAX_DISTANCE]
            if len(close_rows) < len(rows):
                print(f"[rag] dropped {len(rows) - len(close_rows)} results with dist > {MAX_DISTANCE}")
            rows = close_rows

            if not rows:
                return "在当前设备的知识库中未找到相关信息。"

            # Label each piece with its source, so the AI can say where the answer came from
            parts = []
            for r in rows:
                content, page, title = r[0], r[3], r[4]
                source = f"[Source: {title}, page {page}]" if page else f"[Source: {title}]"
                parts.append(f"{source}\n{content}")
            return "\n---\n".join(parts)

    except Exception as e:
        print("[rag] ERROR:", repr(e))
        return f"知识库检索异常: {str(e)}"
