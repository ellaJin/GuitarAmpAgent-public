# app/dao/rag_dao.py
from typing import Optional

# 精準的 FX Loop 觸發詞，避免單獨出現 "return"（如 "return to default settings"）誤觸加分
_FX_LOOP_PHRASES = (
    "fx loop",
    "fx-loop",
    "effect loop",
    "effects loop",
    "send/return",
    "send / return",
    "send and return",
    "send & return",
    "4 cable",
    "4-cable",
    "4cm",
)


# ivfflat index: the chunks are grouped into 100 "lists" (lists=100).
# By default pgvector searches only 1 list (probes=1), THEN filters by device.
# If that one list has no chunks for this device, search returns 0 rows,
# even though the manual is in the database. Searching all 100 lists fixes this.
# Our data is small (a few thousand chunks), so this is still fast.
# If the data grows a lot, lower this number and measure speed vs. hit rate.
IVFFLAT_PROBES = 100


def _detect_boost_keyword(user_query: str) -> Optional[str]:
    q = (user_query or "").strip().lower()
    if not q:
        return None
    if any(phrase in q for phrase in _FX_LOOP_PHRASES):
        return "%FX LOOP%"
    return None


def query_chunks_by_vector(
    conn,
    kb_source_id: str,
    vector_str: str,
    user_query: str = "",
    limit: int = 6,
    boost_weight: float = 0.2,
    device_model_id: Optional[str] = None,
    user_id: Optional[str] = None,
):
    """
    Two-stage retrieval (Index-friendly + lightweight keyword rerank):
    1) Inner query uses pure `ORDER BY c.embedding <=> %s::vector ASC`
       so pgvector ivfflat/hnsw index can be utilized to fetch top candidates.
    2) Outer query applies keyword boost only on the candidate pool and returns top `limit`.
    """
    boost_keyword = _detect_boost_keyword(user_query) or ""

    # Which manuals to search:
    # - With device_model_id: ALL manuals of this device model (e.g. GT-1 has 3 manuals,
    #   each in its own kb_source). Only public ones or the user's own uploads,
    #   so one user never sees another user's private files.
    # - Without it: the old way, one kb_source only.
    if device_model_id:
        where_sql = (
            "k.device_model_id = %s AND k.is_active "
            "AND (k.is_public OR k.user_id::text = %s)"
        )
        where_params = (device_model_id, str(user_id or ""))
    else:
        where_sql = "d.kb_source_id = %s"
        where_params = (kb_source_id,)
    # 取候選池（至少 20 筆或 limit 的 4 倍），確保加分後有機會把相關段落往前推
    candidate_limit = max(limit * 4, 20)

    with conn.cursor() as cur:
        # SET LOCAL only lasts for this transaction, so other queries aren't affected.
        # (SET can't take a query parameter, so the int() keeps it safe.)
        cur.execute(f"SET LOCAL ivfflat.probes = {int(IVFFLAT_PROBES)}")
        cur.execute(
            f"""
            WITH candidates AS (
                SELECT
                    c.content,
                    (c.embedding <=> %s::vector) AS raw_dist,
                    c.document_id,
                    c.meta->>'page' AS page,
                    d.title
                FROM chunks c
                JOIN documents d ON d.id = c.document_id
                JOIN kb_sources k ON k.id = d.kb_source_id
                WHERE {where_sql}
                ORDER BY c.embedding <=> %s::vector ASC
                LIMIT %s
            )
            SELECT
                content,
                raw_dist,
                document_id,
                page,
                title
            FROM candidates
            ORDER BY
                (raw_dist - CASE
                    WHEN %s != '' AND content ILIKE %s THEN %s
                    ELSE 0
                END) ASC
            LIMIT %s
            """,
            (
                vector_str,
                *where_params,
                vector_str,
                candidate_limit,
                boost_keyword,
                boost_keyword,
                boost_weight,
                limit,
            ),
        )
        return cur.fetchall()