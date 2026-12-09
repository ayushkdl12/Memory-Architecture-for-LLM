from uuid import UUID
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
import numpy as np
from ..models import Message, MessageEmbedding


def session_chunks(db, sid, exclude=None):
    query = select(Message).where(Message.session_id == sid, Message.role == "user")
    if exclude is not None:
        query = query.where(Message.message_id != exclude)
    rows = db.scalars(query.order_by(Message.created_at, Message.message_id))
    return [dict(id=str(m.message_id), source=str(sid), text=m.content, kind="User turn") for m in rows]


def atom_item(a):
    return dict(id=str(a.memory_id), source=str(a.session_id) if a.session_id else "Saved memory",
                source_quote=a.source_quote, kind=a.memory_type, text=a.content, subject=a.subject, attribute=a.attribute, value=a.value)


def vector_context(db, sid, message, llm):
    chunks = session_chunks(db, sid, message.message_id)
    if not chunks:
        return "", []
    query = np.asarray(llm.embed([message.content])[0])
    cache_key = llm.embedding_cache_key() if hasattr(llm, "embedding_cache_key") else None
    ids = [UUID(c["id"]) for c in chunks]
    vectors = {}
    if cache_key:
        vectors.update(db.execute(select(MessageEmbedding.message_id, MessageEmbedding.vector).where(
            MessageEmbedding.model_key == cache_key, MessageEmbedding.message_id.in_(ids))).all())
    missing = [c for c in chunks if UUID(c["id"]) not in vectors]
    for start in range(0, len(missing), 32):
        batch = missing[start:start+32]
        records = []
        for chunk, vector in zip(batch, llm.embed([c["text"] for c in batch]), strict=True):
            mid = UUID(chunk["id"])
            vectors[mid] = vector
            records.append(dict(message_id=mid, model_key=cache_key, vector=vector))
        if cache_key:
            db.execute(insert(MessageEmbedding).values(records).on_conflict_do_nothing())
    matrix = np.asarray([vectors[mid] for mid in ids])
    scores = matrix @ query / np.maximum(np.linalg.norm(matrix,axis=1)*np.linalg.norm(query),1e-12)
    ranked = sorted(zip(scores,chunks),key=lambda entry:entry[0],reverse=True)[:8]
    items = [dict(chunk, score=float(score)) for score,chunk in ranked]
    context = "\n".join(r["text"] for r in items)[:1200]
    offset = 0
    for item in items:
        item["injected"] = offset < len(context)
        offset += len(item["text"]) + 1
    return context, items
