"""Run with backend on PYTHONPATH, local Ollama and a dedicated phase1 database."""
import json
import os
from pathlib import Path
from urllib.request import urlopen

if not os.environ.get("DATABASE_URL", "").split("/")[-1].startswith("memory_phase1_"):
    raise SystemExit("Use a dedicated memory_phase1_ database")
from app.database import SessionLocal
from app.demo import get_or_create_demo_user
from app.models import ChatSession, MemoryAtom, Message
from app.provider import get_llm
from app.services.extractor import MemoryExtractor
from app.services.temporal import TemporalManager
from sqlalchemy import select

scenarios = {
    "GOAL": ["My running distance goal is 5 km.", "My reading target is 12 books.",
             "My running distance goal is now 10 km."],
    "PREFERENCE": ["I prefer Solarized for my editor theme.", "I prefer Dracula for my terminal theme.",
                   "I now prefer Nord for my editor theme."],
}
filler = """hi|hello|hey|hiya|howdy|good morning|good evening|good afternoon|good night|bye|goodbye|see you|take care|thanks|thank you|many thanks|thanks a lot|cheers|ok|okay|okay then|alright|sure|yep|yeah|yes|no|nope|nah|fine|great|cool|nice|awesome|perfect|got it|understood|sounds good|all right|right|indeed|hmm|hm|uh|um|oh|aha|wow|lol|haha""".split("|")
llm = get_llm()
model_calls = []
class RecordedModel:
    def complete_json(self, prompt, *, schema=None):
        reply = llm.complete_json(prompt, schema=schema)
        model_calls.append(reply)
        return reply

extractor = MemoryExtractor(RecordedModel())
result = {"model":llm.chat_model, "scenarios":{}}
with urlopen(llm.base_url.rstrip("/")+"/api/tags") as response:
    result["model_digests"] = {m["name"]:m["digest"] for m in json.load(response)["models"]}
for kind, messages in scenarios.items():
    steps = []
    with SessionLocal() as db:
        user = get_or_create_demo_user(db)
        assert not db.scalar(select(MemoryAtom).limit(1))
        chat = ChatSession(user_id=user.user_id,title=kind)
        db.add(chat)
        db.flush()
        for i, text in enumerate(messages):
            msg = Message(session_id=chat.session_id,role="user",content=text)
            db.add(msg)
            db.flush()
            model_calls.clear()
            atoms = extractor.extract(text, "\n".join("user: "+m for m in messages[:i]))
            actions = TemporalManager(db).process_atoms(user.user_id,chat.session_id,msg.message_id,atoms)
            active = db.scalars(select(MemoryAtom).where(MemoryAtom.is_active)).all()
            steps.append(dict(message=text,model_outputs=list(model_calls),actions=[a.action for a in actions],
                              active=[[a.memory_type,a.subject,a.attribute,a.value,str(a.memory_id)] for a in active]))
            print(kind, i, steps[-1]["active"],flush=True)
    result["scenarios"][kind] = steps
result["trivial"] = {s:extractor.extract(s,"") for s in filler}
Path(__file__).with_name("results.json").write_text(json.dumps(result, indent=2)+"\n")

assert len(result["trivial"]) == 50 and not any(result["trivial"].values())
for kind, expected in [("GOAL", {"10 km", "12 books"}), ("PREFERENCE", {"Nord","Dracula"})]:
    first, pair, final = result["scenarios"][kind]
    assert all(step["model_outputs"] for step in (first, pair, final))
    assert [step["actions"] for step in (first, pair, final)] == [["INSERT"],["INSERT"],["UPDATE_NEW"]]
    assert {row[3] for row in final["active"] if row[0] == kind} == expected
    unchanged = {r[4] for r in pair["active"]} - {r[4] for r in first["active"]}
    assert len(unchanged) == 1 and unchanged <= {r[4] for r in final["active"]}
print("Both corrections preserved the independent record. Zero atoms on 50 trivial turns.")
