# app/scripts/reingest_chunks.py
"""
Rebuild the manual chunks (text pieces + vectors) for documents that have none.

Why this exists:
  The database was restored from a dump that had documents and jobs, but no chunks,
  so vector search always returned 0 results. This script re-runs ONLY the
  chunk -> embed -> save steps. It does NOT re-run the effect/MIDI extraction,
  so it won't create duplicate effect data or spend extra LLM calls.

Run inside the backend container:
  docker compose exec backend python -m app.scripts.reingest_chunks --dry-run
  docker compose exec backend python -m app.scripts.reingest_chunks

--rebuild: rebuild EVERY document, even ones that already have chunks
  (use this after changing how PDFs are split, e.g. section headings / icon fonts).
  New chunks are embedded first; the old chunks are replaced in ONE transaction
  only after that works, so a failure halfway never leaves a manual with no chunks.
  docker compose exec backend python -u -m app.scripts.reingest_chunks --rebuild
"""
import json
import os
import sys

from app.db import get_db_con
from app.dao import device_dao, job_dao
from app.service.doc_factory import DocProcessorFactory
from app.service.doc_processing.strategy_router import pick_profile
from app.service.embeddings_retry import embed_documents_resilient
from app.service.kb_ingestion_service import qwen_embeddings, _build_device_name_from_ctx

# PDFs may live in different places depending on how the app was started
SEARCH_DIRS = ["uploads", "/app/uploads", "/app/src/uploads", "src/uploads"]


def find_file(file_name: str) -> str | None:
    for base in SEARCH_DIRS:
        path = os.path.join(base, file_name)
        if os.path.exists(path):
            return path
    return None


def latest_job_per_document(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (j.document_id) j.id, j.document_id
            FROM kb_ingestion_jobs j
            WHERE j.document_id IS NOT NULL
            ORDER BY j.document_id, j.created_at DESC
            """
        )
        return cur.fetchall()


def chunk_count(conn, document_id) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM chunks WHERE document_id = %s", (document_id,))
        return cur.fetchone()[0]


def main(dry_run: bool, rebuild: bool = False) -> None:
    with get_db_con() as conn:
        jobs = latest_job_per_document(conn)

    print(f"Found {len(jobs)} documents")
    done = 0
    for job_id, document_id in jobs:
        with get_db_con() as conn:
            existing = chunk_count(conn, document_id)
            ctx = job_dao.get_job_context(conn, str(job_id))
        name = ctx.get("file_name") if ctx else None
        if existing > 0 and not rebuild:
            print(f"- skip {name}: already has {existing} chunks")
            continue
        if not ctx or not name:
            print(f"- skip document {document_id}: no job context or file name")
            continue

        path = find_file(name)
        if not path:
            print(f"- MISSING FILE {name} (looked in {SEARCH_DIRS})")
            continue

        profile = pick_profile(ctx)
        device_name = _build_device_name_from_ctx(ctx)
        processor = DocProcessorFactory.get_processor(path, profile=profile)
        chunks = processor.process_to_chunks(path, profile=profile)
        print(f"- {device_name}: {name} -> {len(chunks)} chunks (profile={profile.name})", flush=True)
        if dry_run or not chunks:
            continue

        texts = [c.page_content for c in chunks]
        vectors = []
        step = 32
        for start in range(0, len(texts), step):
            batch = texts[start:start + step]
            vectors.extend(embed_documents_resilient(qwen_embeddings, batch, batch_size=step, max_retries=5))
            print(f"  embedded {len(vectors)}/{len(texts)}", flush=True)

        rows = []
        for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
            meta = dict(chunk.metadata or {})
            meta.update({
                "device_name": device_name,
                "brand": ctx.get("brand"),
                "model": ctx.get("model"),
                "variant": ctx.get("variant"),
                "doc_type": ctx.get("doc_type"),
                "source_type": ctx.get("source_type"),
                "chunk_profile": profile.name,
            })
            vector_str = "[" + ",".join(f"{float(x):.8f}" for x in vector) + "]"
            rows.append((ctx.get("user_id"), document_id, i, chunk.page_content, vector_str, json.dumps(meta)))

        with get_db_con() as conn:
            if existing > 0:
                # Replace the old chunks in the same transaction as the insert.
                # effect_chunk_refs points at chunk ids (no foreign key), so clear those first.
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM effect_chunk_refs WHERE chunk_id IN "
                        "(SELECT id FROM chunks WHERE document_id = %s)",
                        (document_id,),
                    )
                    cur.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
                print(f"  replacing {existing} old chunks")
            device_dao.insert_document_chunks(conn, ctx.get("user_id"), document_id, rows)
            conn.commit()
        done += 1
        print(f"  saved {len(rows)} chunks")

    print(f"Finished. Rebuilt {done} documents." + (" (dry run, nothing saved)" if dry_run else ""))


if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv, rebuild="--rebuild" in sys.argv)
