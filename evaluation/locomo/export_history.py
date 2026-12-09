"""Export session dates, speaker names, turn order and captions for the chat history."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
public = ROOT / "frontend/public"
transcripts = json.loads((public / "locomo-traces.json").read_text())["sessions"]
archive = []
for sample in json.loads((ROOT / "data/locomo10.json").read_text()):
    conv = sample["conversation"]
    cid = sample["sample_id"]
    sessions = []
    for key in sorted((k for k in conv if k.startswith("session_") and k[8:].isdigit()),
                      key=lambda k: int(k[8:])):
        ids = []
        captions = {}
        for turn in conv[key]:
            tid = turn["dia_id"]
            assert transcripts[cid][tid]["text"] == turn["speaker"] + ": " + turn["text"]
            ids.append(tid)
            if turn.get("blip_caption"):
                captions[tid] = turn["blip_caption"]
        sessions.append(dict(number=int(key[8:]), date=conv[key+"_date_time"], turns=ids, captions=captions))
    archive.append(dict(id=cid, speakers=[conv["speaker_a"], conv["speaker_b"]], sessions=sessions))
(public / "locomo-history.json").write_text(json.dumps(archive, ensure_ascii=False, separators=(",",":")))
