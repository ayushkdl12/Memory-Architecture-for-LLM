"""Replay the same saved source turns for each memory strategy in a rollback-only transaction."""
from time import perf_counter
import numpy as np
from sqlalchemy import select
from ..models import MemoryAtom, Message, User
from .context import assemble_memory_context
from .extractor import MemoryExtractor
from .retrieval import RetrievalEngine
from .temporal import TemporalManager

BUDGET = 768


class ReplayIndex:
    def __init__(self, ids, vectors):
        self.ids = ids
        matrix = np.asarray(vectors)
        self.matrix = matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12) if ids else None

    def query(self, embedding, top_k, user_id=None):
        # The replay index is built from a single user's rows, so user_id is
        # accepted for the VectorStore contract but needs no extra filtering.
        if self.matrix is None:
            return []
        scores = self.matrix @ embedding / max(np.linalg.norm(embedding), 1e-12)
        return [dict(memory_id=self.ids[i], score=float(scores[i]))
                for i in np.argsort(-scores, kind="stable")[:top_k]]


def compare(db, session_id, question, llm):
    source = list(reversed(db.scalars(select(Message).where(Message.session_id == session_id,
                           Message.role == "user").order_by(Message.created_at.desc(),
                           Message.message_id.desc()).limit(6)).all()))
    user = User(name="Temporary replay")
    db.add(user)
    db.flush()
    extractor = MemoryExtractor(llm)
    previous = []
    previous_id = None
    manager = TemporalManager(db)
    for message in source:
        atoms = extractor.extract(message.content, "\n".join(previous[-3:]))
        manager.withdraw_previous(user.user_id, message.content, previous_id)
        previous_id = message.message_id
        manager.process_atoms(user.user_id, session_id, message.message_id, atoms)
        previous.append("user: " + message.content)
    active = db.scalars(select(MemoryAtom).where(MemoryAtom.user_id==user.user_id,MemoryAtom.is_active.is_(True))).all()
    index = ReplayIndex([str(a.memory_id) for a in active], llm.embed([a.content for a in active]) if active else [])
    ranked = RetrievalEngine(db,index,llm).retrieve(user.user_id,question)
    atom_block, included = assemble_memory_context(ranked)
    excerpts = [f"Turn {i+1}: {m.content}" for i,m in enumerate(source)]
    raw_index = ReplayIndex(list(range(len(excerpts))), llm.embed(excerpts) if excerpts else [])
    raw = [excerpts[r["memory_id"]] for r in raw_index.query(llm.embed([question])[0],8)]
    quotes = [r["atom"].source_quote for r in included if r["atom"].source_quote]
    blocks = {"none":"", "raw":"\n".join(raw), "atoms":atom_block,
              "hybrid":atom_block.encode()[:BUDGET//2].decode(errors="ignore")+"\n"+"\n".join(dict.fromkeys(raw+quotes))}
    results = {}
    for arm, block in blocks.items():
        context = block.encode()[:BUDGET].decode(errors="ignore")
        start = perf_counter()
        pieces = []
        first = None
        for chunk in llm.stream_chat(system="Answer briefly using current facts. If unavailable, say Unknown.",
                                     turns=[],new_user_text=f"Context:\n{context}\nQuestion: {question}"):
            if chunk.text:
                if first is None:
                    first = perf_counter()-start
                pieces.append(chunk.text)
        results[arm] = dict(answer="".join(pieces), context=context, generation_ttft=first,
                            generation_seconds=perf_counter()-start)
    return dict(source_turns=len(source),results=results)
