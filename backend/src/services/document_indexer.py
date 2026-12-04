"""
Single-document admin indexer.

Pipeline (one file at a time, called from POST /admin/documents):
  1. SHA-256 of file bytes → `doc_hash`
  2. Qdrant lookup: does any chunk already carry this hash?
       → YES: exact duplicate, return early (no work, no Qdrant writes)
  3. Qdrant lookup: does any chunk share the same source filename but a
     different hash? → modified version → delete old chunks first
  4. Load + smart-chunk via existing pipeline
  5. Stamp `doc_hash` into every chunk's metadata
  6. add_documents() to the live vectorstore (hybrid index)
  7. Invalidate the semantic cache (KB changed → cached answers are stale)
"""
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from qdrant_client.models import FieldCondition, Filter, MatchValue

from backend.src.api.core.config import settings
from backend.src.services.document_loader import load_document
from backend.src.services.ingestion import smart_chunk_kb_docs

logger = logging.getLogger(__name__)


@dataclass
class IndexResult:
    status: str           # "indexed" | "duplicate" | "replaced" | "empty"
    source: str
    doc_hash: str
    chunks_indexed: int = 0
    chunks_removed: int = 0   # > 0 when an older version was deleted
    message: str = ""


@dataclass
class DeleteResult:
    status: str            # "deleted" | "not_found"
    source: str
    chunks_removed: int = 0
    message: str = ""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _qdrant_client(vectorstore):
    """Reuse the orchestrator's QdrantClient — no extra connection."""
    return vectorstore.client


def _find_by_hash(vectorstore, doc_hash: str) -> bool:
    """True if at least one point already carries this exact content hash."""
    client = _qdrant_client(vectorstore)
    flt = Filter(
        must=[FieldCondition(key="metadata.doc_hash", match=MatchValue(value=doc_hash))]
    )
    hits, _ = client.scroll(
        collection_name=settings.qdrant_collection,
        scroll_filter=flt,
        limit=1,
        with_payload=False,
        with_vectors=False,
    )
    return len(hits) > 0


def _delete_by_source(vectorstore, source: str) -> int:
    """Delete every point whose `metadata.source == source`. Returns removed count."""
    client = _qdrant_client(vectorstore)
    flt = Filter(
        must=[FieldCondition(key="metadata.source", match=MatchValue(value=source))]
    )
    # Count first (for the response payload) then delete.
    try:
        count = client.count(
            collection_name=settings.qdrant_collection,
            count_filter=flt,
            exact=True,
        ).count
    except Exception:
        count = 0

    if count > 0:
        client.delete(collection_name=settings.qdrant_collection, points_selector=flt)
        logger.info(f"[INDEXER] Removed {count} stale chunks for '{source}'")
    return count


def index_uploaded_file(
    file_bytes: bytes,
    filename: str,
    save_dir: Path,
    vectorstore,
    semantic_cache=None,
) -> IndexResult:
    """End-to-end ingestion of one uploaded file with dedup.

    `vectorstore` is the live QdrantVectorStore held by the orchestrator —
    add_documents() writes through it so the next chat call sees new chunks
    without restart.
    """
    doc_hash = _sha256(file_bytes)
    source = Path(filename).name  # strip any client-supplied path traversal

    # ── Step 1: exact duplicate? ─────────────────────────────────────────
    if _find_by_hash(vectorstore, doc_hash):
        logger.info(f"[INDEXER] '{source}' is an exact duplicate (hash={doc_hash[:12]}…)")
        return IndexResult(
            status="duplicate",
            source=source,
            doc_hash=doc_hash,
            message="Ce document est déjà indexé (contenu identique).",
        )

    # ── Step 2: persist file to disk (overwrites any previous version) ──
    save_dir.mkdir(parents=True, exist_ok=True)
    file_path = save_dir / source
    file_path.write_bytes(file_bytes)

    # ── Step 3: modified version of an existing file? Replace old chunks ─
    chunks_removed = _delete_by_source(vectorstore, source)

    # ── Step 4: load + chunk through the existing pipeline ───────────────
    docs = load_document(str(file_path))
    if not docs:
        return IndexResult(
            status="empty",
            source=source,
            doc_hash=doc_hash,
            chunks_removed=chunks_removed,
            message="Aucun contenu exploitable n'a pu être extrait de ce document.",
        )

    chunks = smart_chunk_kb_docs(docs)
    if not chunks:
        return IndexResult(
            status="empty",
            source=source,
            doc_hash=doc_hash,
            chunks_removed=chunks_removed,
            message="Le document ne contient aucun chunk indexable après nettoyage.",
        )

    # ── Step 5: stamp the hash on every chunk so future dedup works ──────
    # `indexed_at` (ISO-8601 UTC) is stamped alongside it so the admin UI can
    # show an import date. Chunking itself is untouched.
    indexed_at = datetime.now(timezone.utc).isoformat()
    for c in chunks:
        c.metadata["doc_hash"] = doc_hash
        c.metadata["indexed_at"] = indexed_at

    # ── Step 6: hybrid upsert ────────────────────────────────────────────
    vectorstore.add_documents(chunks)
    logger.info(f"[INDEXER] Indexed {len(chunks)} chunks from '{source}'")

    # ── Step 7: KB changed → semantic cache is now stale ─────────────────
    if semantic_cache is not None:
        try:
            removed = semantic_cache.invalidate_all()
            logger.info(f"[INDEXER] Semantic cache invalidated ({removed} entries dropped)")
        except Exception as e:
            logger.warning(f"[INDEXER] Cache invalidation failed (non-fatal): {e}")

    return IndexResult(
        status="replaced" if chunks_removed > 0 else "indexed",
        source=source,
        doc_hash=doc_hash,
        chunks_indexed=len(chunks),
        chunks_removed=chunks_removed,
        message=(
            f"Document indexé ({len(chunks)} chunks). "
            f"{chunks_removed} ancien(s) chunk(s) remplacé(s)."
            if chunks_removed > 0
            else f"Document indexé ({len(chunks)} chunks)."
        ),
    )


def _file_mtime_iso(save_dir: Optional[Path], source: str) -> Optional[str]:
    """Fallback import date: on-disk mtime for docs indexed before `indexed_at`."""
    if save_dir is None:
        return None
    try:
        path = save_dir / source
        if path.exists():
            return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    except Exception:
        pass
    return None


def list_indexed_documents(vectorstore, save_dir: Optional[Path] = None) -> list[dict]:
    """Aggregate every indexed chunk by `metadata.source`.

    Walks the whole collection with a paginated scroll (Qdrant returns a
    `next_page_offset` we feed back in until it's None), so no document is
    missed on large corpora. For each source returns its chunk count, the
    content hash, the import date, and the per-`content_type` breakdown
    (text / table / image_caption / …).

    `save_dir` is optional and only used to recover an import date for
    documents indexed before `indexed_at` existed (falls back to file mtime).
    """
    client = _qdrant_client(vectorstore)
    agg: dict[str, dict] = {}
    offset = None

    while True:
        points, offset = client.scroll(
            collection_name=settings.qdrant_collection,
            limit=256,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for p in points:
            meta = (p.payload or {}).get("metadata") or {}
            source = meta.get("source")
            if not source:
                continue
            entry = agg.get(source)
            if entry is None:
                entry = {
                    "source": source,
                    "chunks": 0,
                    "doc_hash": meta.get("doc_hash"),
                    "indexed_at": meta.get("indexed_at"),
                    "content_types": {},
                }
                agg[source] = entry
            entry["chunks"] += 1
            if entry["doc_hash"] is None:
                entry["doc_hash"] = meta.get("doc_hash")
            if entry["indexed_at"] is None:
                entry["indexed_at"] = meta.get("indexed_at")
            ctype = meta.get("content_type") or "unknown"
            entry["content_types"][ctype] = entry["content_types"].get(ctype, 0) + 1

        if offset is None:
            break

    # Legacy documents carry no `indexed_at` → recover it from the file on disk.
    for entry in agg.values():
        if entry["indexed_at"] is None:
            entry["indexed_at"] = _file_mtime_iso(save_dir, entry["source"])

    documents = sorted(agg.values(), key=lambda d: d["source"])
    logger.info(f"[INDEXER] Listed {len(documents)} indexed document(s)")
    return documents


def delete_document(
    source: str,
    save_dir: Path,
    vectorstore,
    semantic_cache=None,
) -> DeleteResult:
    """Remove a document from the KB: Qdrant chunks + on-disk file + cache.

    Deletes every chunk whose `metadata.source == source`, drops the persisted
    file if present, then invalidates the semantic cache (non-fatal) since the
    KB changed. Returns status "not_found" when nothing matched anywhere.
    """
    source = Path(source).name  # strip any client-supplied path traversal

    chunks_removed = _delete_by_source(vectorstore, source)

    file_path = save_dir / source
    file_existed = file_path.exists()
    if file_existed:
        file_path.unlink()
        logger.info(f"[INDEXER] Removed file from disk: '{source}'")

    # ── Nothing to delete anywhere → not found ───────────────────────────
    if chunks_removed == 0 and not file_existed:
        logger.info(f"[INDEXER] '{source}' not found (no chunks, no file)")
        return DeleteResult(
            status="not_found",
            source=source,
            message="Aucun document indexé ne correspond à ce nom de fichier.",
        )

    # ── KB changed → semantic cache is now stale ─────────────────────────
    if semantic_cache is not None:
        try:
            removed = semantic_cache.invalidate_all()
            logger.info(f"[INDEXER] Semantic cache invalidated ({removed} entries dropped)")
        except Exception as e:
            logger.warning(f"[INDEXER] Cache invalidation failed (non-fatal): {e}")

    logger.info(f"[INDEXER] Deleted '{source}' ({chunks_removed} chunks)")
    return DeleteResult(
        status="deleted",
        source=source,
        chunks_removed=chunks_removed,
        message=f"Document supprimé ({chunks_removed} chunk(s) retiré(s)).",
    )
