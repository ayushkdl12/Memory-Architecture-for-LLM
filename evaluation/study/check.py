"""Exercise document study through HTTP using the configured model and an isolated database."""
import json
import os
import sys
from pathlib import Path
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"backend"))
if not os.environ.get("DATABASE_URL"):
    raise SystemExit("Set a disposable DATABASE_URL.")
from app.main import app

text = ("Station Kestrel holds 17 sealed containers. Each container has a blue label. "
        "The sample inspection takes place every Thursday. Maren signs the inspection log.")
client = TestClient(app)
response = client.post("/api/documents/upload", files={"file":("station-manual.txt",text,"text/plain")})
response.raise_for_status()
url = "/api/documents/"+response.json()["doc_id"]
checks = [("ask","How many sealed containers does Station Kestrel hold?","short answer"),
          ("ask","What is the station's telephone number?","short answer"),
          ("notes","","short answer"),
          *[("quiz","",kind) for kind in ["short answer","multiple choice","true or false"]]]
results = []
try:
    for mode, question, kind in checks:
        response = client.post(url+"/study", json=dict(mode=mode,question=question,quiz_type=kind))
        results.append(dict(mode=mode,question=question,format=kind,status=response.status_code,
                            response=response.json()))
finally:
    client.delete(url).raise_for_status()
Path(__file__).with_name("results.json").write_text(json.dumps(results,indent=2)+"\n")
