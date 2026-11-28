"""Measure warm retrieval on PostgreSQL and the default NumPy index.
Index construction is outside timing. Use a new disposable database.
"""
import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"backend"))
if not os.getenv("DATABASE_URL"):
    raise SystemExit("Use a disposable database")
from app.database import SessionLocal
from app.demo import get_or_create_demo_user
from app.models import MemoryAtom
from app.provider import get_llm
from app.services.context import assemble_memory_context
from app.services.retrieval import RetrievalEngine
from app.vectorstore import NumpyVectorStore
from sqlalchemy import insert,select,text

def run():
    llm=get_llm()
    rng=np.random.default_rng(827)
    queries=["What is the deadline?", "Who is my manager?", "What is my project?",
             "Where do I work?", "Which editor do I prefer?"]
    qvectors=np.asarray(llm.embed(queries),dtype=np.float32)
    results=[]
    with SessionLocal() as db, tempfile.TemporaryDirectory() as directory:
        user=get_or_create_demo_user(db)
        if db.scalar(select(MemoryAtom).limit(1)):
            raise RuntimeError("Use an empty database")
        vs=NumpyVectorStore(directory,llm)
        rows=[]
        for n in [100,1000,5000]:
            new=[]
            for i in range(len(rows),n):
                uid=uuid4()
                content=f"Synthetic profile record number {i}"
                new.append(dict(memory_id=uid,user_id=user.user_id,memory_type="FACT",category="scale",
                                subject="user",attribute=str(i),value=str(i),content=content,priority="MEDIUM"))
                # A synthetic corpus clustered around the test queries exercises actual SQL hydration and ranking.
                vector=qvectors[i%len(queries)]+rng.normal(0,.012,qvectors.shape[1])
                vs.records.append(dict(memory_id=str(uid),content=content,metadata={},vector=vector.tolist()))
            db.execute(insert(MemoryAtom),new)
            db.flush()
            rows.extend(new)
            vs._rebuild_matrix()
            engine=RetrievalEngine(db,vs,llm)
            samples=[]
            for i in range(25):
                start=time.perf_counter()
                atoms=engine.retrieve(user.user_id,queries[i%len(queries)])
                assemble_memory_context(atoms)
                elapsed=(time.perf_counter()-start)*1000
                assert len(atoms)==8
                if i>=5:
                    samples.append(elapsed)
            sqlbytes=db.scalar(text("SELECT pg_total_relation_size('memory_atoms')"))
            results.append(dict(size=n,median_ms=float(np.median(samples)),p95_ms=float(np.percentile(samples,95)),
                                samples_ms=samples,postgres_table_and_indexes_bytes=sqlbytes,
                                numpy_files_bytes=sum(p.stat().st_size for p in Path(directory).iterdir())))
        return dict(hardware=platform.machine(),os=platform.platform(),embedding=llm.embed_model,results=results)

if __name__=="__main__":
    Path(__file__).with_name("results.json").write_text(json.dumps(run(),indent=2)+"\n")
