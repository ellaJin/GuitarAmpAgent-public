# app/service/kb_ingestion_service.py
import logging
import os
import json
from typing import Any, Dict, Optional
import time

from app.db import get_db_con
from app.dao import device_dao
from app.dao import job_dao
from app.service.doc_factory import DocProcessorFactory
from app.llm.embeddings_factory import EmbeddingsFactory, EmbeddingsConfig
from app.service.effects.pipeline import EffectExtractionPipeline
from app.service.doc_processing.strategy_router import pick_profile, should_run_effect_pipeline

from app.service.embeddings_retry import embed_documents_resilient

logger = logging.getLogger(__name__)

UPLOAD_DIR = "uploads"

# Initialize embeddings once (module-level singleton) to avoid repeated loading.
qwen_embeddings = EmbeddingsFactory.create(EmbeddingsConfig(provider="qwen"))

#第 23～33 行 _build_device_name_from_ctx：把品牌、型號、版本組成設備名稱，例如 "Mooer GE150 Pro"
def _build_device_name_from_ctx(ctx: Dict[str, Any]) -> str:
    """Build a human-readable device name from job context."""
    brand = (ctx.get("brand") or "").strip()
    model = (ctx.get("model") or "").strip()
    variant = (ctx.get("variant") or "").strip()

    name = f"{brand} {model}".strip()
    if variant and variant.lower() not in model.lower():
        name = f"{name} {variant}".strip()

    return name or "Device"

#第 36～49 行 _resolve_file_path：找出上傳的 PDF 放在哪裡
def _resolve_file_path(ctx: Dict[str, Any]) -> str:
    """
    Resolve the local file path for the source document.
    Checks for 'file_path' (absolute) or 'file_name' (relative to UPLOAD_DIR).
    """
    file_path = ctx.get("file_path")
    if file_path:
        return file_path

    file_name = ctx.get("file_name")
    if not file_name:
        raise ValueError("Job context missing 'file_name' or 'file_path'.")

    return os.path.join(UPLOAD_DIR, file_name)
#第 51～53 行 _log_embed_fail：轉向量失敗時，印出錯誤訊息
def _log_embed_fail(s: int, e: int, err: Exception):
    # s,e are text index range for this batch
    logger.warning(f"⚠️ embedding batch failed [{s}:{e}] err={err!r}")


def process_document_embedding_worker(job_id: str) -> None:
    """
    Background worker:
      - Updates job status through CHUNKING -> EMBEDDING -> READY
      - Parses document into chunks based on profile
      - Generates embeddings and inserts into DB
      - Triggers asynchronous effects enrichment
    """
    # 0) Load job context from DB (single source of truth)
    # time.sleep(0.5)拿到「要處理哪份文件、什麼品牌、什麼類型」
    try:
        with get_db_con() as conn:
            ctx: Optional[Dict[str, Any]] = job_dao.get_job_context(conn, job_id)
    except Exception as e:
        logger.error(f"❌ Failed to load job context for job {job_id}: {e}")
       #try:：「先試試看」
#with get_db_con() as conn:：打開資料庫連線，叫它 conn；用完會自動關閉
#job_dao.get_job_context(conn, job_id)：用工作編號 job_id 去資料庫查這份工作的資訊，例如哪份文件、什麼品牌、什麼類型
#查到的結果存進 ctx（context 的縮寫，意思是「背景資訊」）
#Optional[Dict[str, Any]]：只是標註型別，告訴看代碼的人 ctx 會是一個字典，也可能是空的（None）。它不影響程式怎麼跑。
        try:
            with get_db_con() as conn:
                job_dao.update_job(
                    conn, job_id,
                    status="FAILED", stage="FAILED",
                    progress=100, error=str(e),
                )
                conn.commit()
    #第 2 部分：拿不到怎麼辦（出錯了）
    #except Exception as e:：如果上面出錯（例如資料庫連不上），就跳到這裡，錯誤訊息存在 e
#print(f"❌ Failed to load job context for job {job_id}: {e}")：印出錯誤訊息。f"..." 裡面的 {job_id}、{e} 會被換成實際的值
        except Exception as _e:
            logger.error(f"⚠️ Failed to update job status after context load error: {_e}")
        return

    if not ctx:
        logger.error(f"❌ Job context not found for job {job_id}")
        return

    # --- FIX: Extract variables BEFORE the try block so they are available in except ---
    #97～99	狀態改成 CHUNKING，進度 10% 在108行
    document_id = ctx.get("document_id")
    user_id = ctx.get("user_id")
    file_path = None  # resolved inside the try block, so a bad path marks the job FAILED
    device_name = ctx.get("device_name") or _build_device_name_from_ctx(ctx)
    profile = pick_profile(ctx) #依照文件類型決定剪多大，就是對照表第 3 節
    
    # ----------------------------------------------------------------------------------

    try:
        file_path = _resolve_file_path(ctx)

        # 1) Mark start: CHUNKING,狀態改成 CHUNKING, 從資料庫讀取這份工作的資訊,進度條顯示「正在切」
        with get_db_con() as conn:
            job_dao.update_job(conn, job_id, status="RUNNING", stage="CHUNKING", progress=10)
            conn.commit()

        # 2) Chunk the document using the resolved profile. 切 chunk,把 PDF 剪成小紙條
        processor = DocProcessorFactory.get_processor(file_path, profile=profile)
        chunks = processor.process_to_chunks(file_path, profile=profile)

        if not chunks:
            with get_db_con() as conn:
                job_dao.update_job(
                    conn, job_id,
                    status="FAILED", stage="FAILED",
                    progress=100, error="No chunks extracted",
                )
                conn.commit()
            return

        # 3) Mark: EMBEDDING.狀態改成 EMBEDDING, 進度條顯示「正在轉向量」
        #狀態改成 EMBEDDING，進度 30%
        with get_db_con() as conn:
            job_dao.update_job(conn, job_id, status="RUNNING", stage="EMBEDDING", progress=30)
            conn.commit()

        # 4) Embed chunk texts,轉成向量,用 Qwen 模型算座標，每次 32 段，失敗最多重試 5 次
        texts = [c.page_content for c in chunks]

        # Progress bar: embedding is the slow step, so move 30% -> 90% after each batch.
        # (Before: it stayed at 30% and then jumped to 100%.)
        def _on_batch_done(done: int, total: int) -> None:
            pct = 30 + int(60 * done / max(total, 1))
            try:
                with get_db_con() as conn:
                    job_dao.update_job(conn, job_id, status="RUNNING", stage="EMBEDDING", progress=pct)
                    conn.commit()
            except Exception as e:
                # A failed progress update should not stop the upload.
                logger.warning("progress update failed: %s", e)
        # vectors = qwen_embeddings.embed_documents(texts)
        vectors = embed_documents_resilient(
            qwen_embeddings,
            texts,
        #轉向量：每次送 32 段，失敗最多重試 5 次，等待時間從 1 秒逐漸拉長到最多 20 秒
            batch_size=32,
            max_retries=5,  # 你想更稳就 7
            base_delay_s=1.0,
            max_delay_s=20.0,
            jitter_s=0.5,
            on_batch_error=_log_embed_fail,
            on_batch_done=_on_batch_done,
        )

        # 5) Prepare batch insert payload. 準備資料,每張紙條貼上標籤（品牌、型號、頁碼、用哪種切法）
        chunks_data = []
        for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
            # Convert vector list to string representation for SQL
            vector_str = "[" + ",".join(f"{float(x):.8f}" for x in vector) + "]"

            # Enrich metadata for downstream filtering/debugging
            meta = dict(chunk.metadata or {})
            meta.update({
                "device_name": device_name,
                "brand": ctx.get("brand"),
                "model": ctx.get("model"),
                "variant": ctx.get("variant"),
                "doc_type": ctx.get("doc_type"),
                "source_type": ctx.get("source_type"),
                "chunk_profile": profile.name
            })

            chunks_data.append(
                (
                    user_id,
                    document_id,
                    i,
                    chunk.page_content,
                    vector_str,
                    json.dumps(meta),
                )
            )

        # 6) Insert chunks into DB. 存進資料庫,紙條＋座標＋標籤存進 chunks 表
        with get_db_con() as conn:
            job_dao.update_job(conn, job_id, status="RUNNING", stage="EMBEDDING", progress=95)
            conn.commit()
        with get_db_con() as conn:
            device_dao.insert_document_chunks(conn, user_id, document_id, chunks_data)
            conn.commit()

        # 7) Mark READY: Core ingestion finished.狀態改成 READY,處理完成，可以開始搜尋
        with get_db_con() as conn:
            job_dao.update_job(conn, job_id, status="READY", stage="READY", progress=100)
            conn.commit()

        logger.info(f"✅ READY document {document_id} (job {job_id})")

        # 8) Effects enrichment: Optional step based on source_type
        #擷取效果器參數,只有參數類文件才跑，抓出結構化的效果器資料
        logger.info("%s %s", "ctx=", ctx)
        # use_effect = should_run_effect_pipeline(ctx)
        if not should_run_effect_pipeline(ctx):
            with get_db_con() as conn:
                job_dao.set_enrichment_progress(
                    conn, job_id, enrichment_status="SKIPPED", total=0, done=0
                )
                conn.commit()
            logger.warning(f"⏭️ Effect pipeline skipped for job {job_id}")
        else:
            try:
                pipeline = EffectExtractionPipeline(extractor_kwargs={"device_name": device_name})
                # pipeline = EffectExtractionPipeline(
                #     extractor_kwargs={
                #         "brand": ctx.get("brand"),
                #         "model": ctx.get("model"),
                #         "variant": ctx.get("variant"),
                #         "device_name": device_name,
                #     }
                # )

                with get_db_con() as conn:
                    job_dao.set_enrichment_progress(conn, job_id, enrichment_status="RUNNING", total=0, done=0)
                    conn.commit()

                def on_chunk_done(_chunk, ok: bool, err):
                    with get_db_con() as conn:
                        job_dao.inc_enrichment_done(conn, job_id, delta=1)
                        conn.commit()

                total_effects, processed_pages = pipeline.run(document_id, on_chunk_done=on_chunk_done)
                logger.info(f"--- PIPELINE FINISHED ---")
                logger.info(f"Document ID: {document_id}")
                logger.info(f"Total Effects Saved: {total_effects}, Pages Processed: {processed_pages}")

                with get_db_con() as conn:
                    status = "DONE" if total_effects > 0 else "SKIPPED"
                    job_dao.set_enrichment_progress(conn, job_id, enrichment_status=status, total=total_effects,
                                                    done=total_effects)
                    conn.commit()

            except Exception as e:
                logger.warning(f"⚠️ Effect pipeline failed for doc {document_id}: {e}")
                # Fallback: Update enrichment status to FAILED without crashing the main job
                try:
                    with get_db_con() as conn:
                        job_dao.set_enrichment_progress(conn, job_id, enrichment_status="FAILED", total=0, done=0)
                        conn.commit()
                except Exception:
                    pass

        logger.info(f"[debug] === REACHED STEP 9 checkpoint === job={job_id}")
        # 9) MIDI enrichment: requires BOTH supports_midi=True AND source_type="mixed"
        #擷取 MIDI 資料,只有支援 MIDI 的設備才跑
        try:
            with get_db_con() as conn:
                _supports_midi = device_dao.get_document_device_supports_midi(conn, document_id)
        except Exception as e_midi_check:
            logger.warning(f"⚠️ Could not check supports_midi for doc {document_id}: {e_midi_check}")
            _supports_midi = False

        _source_type = (ctx.get("source_type") or "").strip().lower()
        _run_midi = _supports_midi and _source_type == "mixed"

        if _run_midi:
            try:
                from app.service.midi.pipeline import MidiExtractionPipeline

                with get_db_con() as conn:
                    job_dao.set_midi_enrichment(conn, job_id, status="RUNNING", total=0)
                    conn.commit()

                midi_pipeline = MidiExtractionPipeline(
                    extractor_kwargs={"device_name": device_name}
                )
                total_midi, midi_pages = midi_pipeline.run(document_id)
                logger.info(f"[midi] DONE document={document_id}: "
                    f"total_midi={total_midi}, pages_processed={midi_pages}")

                with get_db_con() as conn:
                    job_dao.set_midi_enrichment(conn, job_id, status="DONE", total=total_midi)
                    conn.commit()

            except Exception as e_midi:
                logger.warning(f"⚠️ MIDI pipeline failed for doc {document_id}: {e_midi}")
                try:
                    with get_db_con() as conn:
                        job_dao.set_midi_enrichment(conn, job_id, status="FAILED", total=0)
                        conn.commit()
                except Exception:
                    pass
        else:
            _skip_reason = (
                f"supports_midi={_supports_midi}, source_type={_source_type!r}"
            )
            logger.warning(f"⏭️ MIDI pipeline skipped for job {job_id} ({_skip_reason})")
            try:
                with get_db_con() as conn:
                    job_dao.set_midi_enrichment(conn, job_id, status="SKIPPED", total=0)
                    conn.commit()
            except Exception:
                pass

    except Exception as e:
        # Handle main processing failures
        with get_db_con() as conn:
            job_dao.update_job(conn, job_id, status="FAILED", stage="FAILED", progress=100, error=str(e))
            conn.commit()
        # document_id is now safe to access here
        logger.error(f"❌ Failed to process document {document_id} (job {job_id}): {e}")