from __future__ import annotations
import threading
import math
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import chromadb
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_client: chromadb.PersistentClient | None = None
_client_lock = threading.Lock()


def _get_client() -> chromadb.PersistentClient:
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                import chromadb
                from chromadb.config import Settings as ChromaSettings
                _client = chromadb.PersistentClient(
                    path=settings.chroma_persist_dir,
                    settings=ChromaSettings(anonymized_telemetry=False),
                )
    return _client


def _collection_name(kb_id: str) -> str:
    return f"kb_{kb_id}"


def get_chroma_collection(kb_id: str):
    client = _get_client()
    name = _collection_name(kb_id)
    root = client.get_or_create_collection(name=name)
    active = (root.metadata or {}).get("active_collection")
    return client.get_collection(name=active) if active else root


def add_chunks(
    kb_id: str,
    chunk_ids: list[str],
    texts: list[str],
    embeddings: list[list[float]],
    metadatas: list[dict] | None = None,
) -> None:
    if not chunk_ids:
        return
    if len(chunk_ids) != len(texts) or len(chunk_ids) != len(embeddings) or any(not id for id in chunk_ids):
        raise ValueError("Chunk IDs, texts and embeddings must match")
    collection = get_chroma_collection(kb_id)
    # Full source metadata lives in SQL. Chroma only accepts primitive values;
    # table context and extraction audit objects must not break document indexing.
    vector_metadata=[{k:v for k,v in row.items() if type(v) in (str,int,bool,float)
        and (type(v) is not float or math.isfinite(v))} or {'chunk_id':chunk_ids[index]}
        for index,row in enumerate(metadatas)] if metadatas is not None else None
    collection.upsert(ids=chunk_ids, documents=texts, embeddings=embeddings, metadatas=vector_metadata)



def search_similar(
    kb_id: str,
    query_embedding: list[float],
    top_k: int | None = None,
) -> list[tuple[str, float, dict]]:
    k = top_k or settings.retrieval_top_k
    try:
        collection = get_chroma_collection(kb_id)
        count = collection.count()
        if not count:
            return []
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=min(k, count),
            include=["metadatas", "distances", "documents"],
        )
        items = []
        if results["ids"] and results["ids"][0]:
            for i, chunk_id in enumerate(results["ids"][0]):
                # Embeddings are unit-normalized and the existing collection uses squared L2.
                # For unit vectors cosine similarity is 1 - squared_distance / 2.
                score = 1.0 - results["distances"][0][i] / 2 if results["distances"] else -1.0
                if not math.isfinite(score):
                    continue
                metadata = results["metadatas"][0][i] if results["metadatas"] else {}
                items.append((chunk_id, score, metadata))
        return items
    except Exception as e:
        logger.exception("Error searching collection %s: %s", _collection_name(kb_id), str(e))
        raise


def delete_collection(kb_id: str) -> None:
    client = _get_client()
    root = client.get_or_create_collection(name=_collection_name(kb_id))
    active = (root.metadata or {}).get("active_collection")
    if active:
        client.delete_collection(name=active)
    client.delete_collection(name=root.name)


def score_chunk_ids(kb_id: str, query_embedding: list[float], chunk_ids: list[str]) -> list[tuple[str, float, dict]]:
    """Score lexical candidates from actual active vectors; never invent relevance."""
    if not chunk_ids:
        return []
    try:
        query = [float(value) for value in query_embedding]
    except (TypeError, ValueError, OverflowError):
        return []
    if not query or not all(math.isfinite(value) for value in query):
        return []
    query_norm = math.hypot(*query)
    if not query_norm or not math.isfinite(query_norm):
        return []
    result = get_chroma_collection(kb_id).get(ids=chunk_ids, include=['embeddings'])
    embeddings = result.get('embeddings')
    if embeddings is None:
        return []
    scored = []
    for chunk_id, embedding in zip(result.get('ids', []), embeddings):
        if chunk_id not in chunk_ids or embedding is None or len(embedding) != len(query):
            continue
        try:
            vector = [float(value) for value in embedding]
        except (TypeError, ValueError, OverflowError):
            continue
        norm = math.hypot(*vector)
        if not norm or not math.isfinite(norm) or not all(math.isfinite(value) for value in vector):
            continue
        score = math.fsum((a / query_norm) * (b / norm) for a, b in zip(query, vector))
        if math.isfinite(score):
            scored.append((chunk_id, min(1.0, max(-1.0, score)), {}))
    return scored


def delete_chunk_ids(kb_id: str, ids: list[str]) -> None:
    if ids:
        get_chroma_collection(kb_id).delete(ids=ids)


def replace_collection(kb_id, ids, texts, embeddings, metadatas):
    """Build a new generation before switching readers; never clear the active index first."""
    import uuid
    client = _get_client()
    root = client.get_or_create_collection(name=_collection_name(kb_id))
    old_name = (root.metadata or {}).get("active_collection")
    staged_name = _collection_name(kb_id) + "_" + uuid.uuid4().hex
    staged = client.create_collection(name=staged_name)
    try:
        if ids:
            if len(ids) != len(embeddings):
                raise ValueError("Embedding count mismatch")
            staged.add(ids=ids, documents=texts, embeddings=embeddings, metadatas=metadatas)
        if staged.count() != len(ids):
            raise RuntimeError("Incomplete staged index")
    except Exception:
        try:
            client.delete_collection(name=staged_name)
        except Exception:
            logger.exception("Could not remove incomplete index %s", staged_name)
        raise
    # If switching raises ambiguously, retain the staged collection for recovery.
    root.modify(metadata={**(root.metadata or {}), "active_collection": staged_name})
    if old_name:
        try:
            client.delete_collection(name=old_name)
        except Exception:
            logger.exception("Inactive index retained for cleanup: %s", old_name)


def delete_document_chunks(kb_id: str, document_id: str) -> None:
    # Let failures propagate: the SQL document must remain if vector deletion fails.
    collection = get_chroma_collection(kb_id)
    collection.delete(where={"document_id": document_id})
