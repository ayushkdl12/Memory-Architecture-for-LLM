"""Read-only conv-26 snapshot evaluation. Run with backend/.venv/bin/python."""
import json
import sys
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from run import ROOT, OUT, embed, ollama

sys.path.insert(0, str(ROOT / "backend"))
from app.config import settings
from app.services.context import build_memory_context

def main(source):
    with create_engine(settings.database_url).connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        atoms = [SimpleNamespace(**dict(r)) for r in conn.execute(text("""
          SELECT a.*, s.title FROM memory_atoms a JOIN chat_sessions s USING(session_id)
          WHERE s.title LIKE 'LoCoMo conv-26 · Session %' ORDER BY memory_id
        """)).mappings()]
    active = [a for a in atoms if a.is_active and a.valid_until is None]
    assert len(active) == 1, "This snapshot protocol expects the single active atom observed in the reviewed database"
    atom = active[0]
    assert atom.memory_type in ('FACT','EVENT','PREFERENCE','RULE')
    qa = json.loads((ROOT/'data/locomo10.json').read_text())[0]
    assert qa['sample_id'] == 'conv-26'
    out = OUT/'snapshot_predictions.jsonl'
    done = {json.loads(s)['id'] for s in out.read_text().splitlines()} if out.exists() else set()
    similarities = embed([q['question'] for q in qa['qa']]) @ embed([atom.content]).T
    with open(source) as f:
        for line in f:
            q = json.loads(line)
            qid = q['question_id']
            if not qid.startswith('conv-26_q') or qid in done:
                continue
            i = int(qid.split('_q')[1])
            assert q['question'] == qa['qa'][i]['question']
            hits = [{'atom':atom}] if similarities[i,0] >= settings.retrieval_min_score else []
            prompt = ('Choose one answer using the available memory. Respond with only its letter.\n'
                      + build_memory_context(hits) + '\nQuestion: '+ q['question']+'\n'
                      + '\n'.join(f'{chr(65+j)}. {v}' for j,v in enumerate(q['choices'])))
            ans = ollama('generate',model='llama3.2:3b',prompt=prompt,stream=False,
                         options={'temperature':0,'seed':42,'num_predict':4},
                         format={'type':'string','enum':list('ABCDEFGHIJ')})['response'].strip().strip('"')
            record = dict(id=qid,type=q['question_type'],gold=q['correct_choice_index'],
                          prediction=ord(ans)-65 if ans in list('ABCDEFGHIJ') else None,
                          selected=str(atom.memory_id) if hits else None,
                          session=atom.title if hits else None)
            with out.open('a') as dest:
                print(json.dumps(record),file=dest)
    print('Snapshot scoring complete', flush=True)

if __name__ == '__main__':
    main(sys.argv[1])
