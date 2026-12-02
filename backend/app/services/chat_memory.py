from sqlalchemy import select
import numpy as np
from ..models import Message


def session_chunks(db, sid, exclude=None):
    query = select(Message).where(Message.session_id == sid, Message.role == "user")
    if exclude is not None:
        query = query.where(Message.message_id != exclude)
    rows = db.scalars(query.order_by(Message.created_at, Message.message_id))
    return [dict(id=str(m.message_id), source=str(sid), text=m.content, kind="User turn") for m in rows]


def atom_item(a):
    return dict(id=str(a.memory_id), source=str(a.session_id) if a.session_id else "Saved memory",
                kind=a.memory_type, text=a.content, subject=a.subject, attribute=a.attribute, value=a.value)


def vector_context(db, sid, message, llm):
    chunks = session_chunks(db, sid, message.message_id)
    if not chunks:
        return "", []
    query = np.asarray(llm.embed([message.content])[0])
    scores = []
    for start in range(0,len(chunks),32):
        matrix = np.asarray(llm.embed([c["text"] for c in chunks[start:start+32]]))
        scores.extend(matrix @ query / np.maximum(np.linalg.norm(matrix,axis=1)*np.linalg.norm(query),1e-12))
    ranked = sorted(zip(scores,chunks),key=lambda entry:entry[0],reverse=True)[:8]
    items = [dict(chunk, score=float(score)) for score,chunk in ranked]
    context = "\n".join(r["text"] for r in items)[:1200]
    offset = 0
    for item in items:
        item["injected"] = offset < len(context)
        offset += len(item["text"]) + 1
    return context, items
