"""Check local Ollama without loading models or reading any datasets."""
import json
from http.client import HTTPConnection
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile


def request(path, body=None):
    # Direct loopback only. No proxy settings or HTTP redirects.
    client = HTTPConnection("127.0.0.1", 11434, timeout=300 if path == "generate" else 15)
    try:
        client.request("GET" if body is None else "POST", "/api/" + path,
                       None if body is None else json.dumps(body),
                       {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Ollama {path} HTTP {response.status}")
        return json.load(response)
    finally:
        client.close()


def inventory(api):
    rows = []
    version = api("version")["version"]
    for entry in api("tags")["models"]:
        tag = entry["name"]
        info = api("show", {"model": tag})
        capabilities = info.get("capabilities") or []
        remote = bool(entry.get("remote_host") or entry.get("remote_model")
                      or info.get("remote_host") or info.get("remote_model")
                      or "cloud" in tag.lower())
        rows.append(dict(tag=tag, digest=entry["digest"], capabilities=capabilities,
                         reader_candidate=bool(entry["digest"] and not remote
                                               and "completion" in capabilities)))
    return dict(version=version, models=rows)


def main():
    root = Path(__file__).resolve().parent
    for folder in ("local-runs", "private", "local-reports", "private-traces"):
        path = root / folder
        if path.resolve() != path:
            raise RuntimeError("Refusing redirected output directory")
        subprocess.run(["git", "check-ignore", "-q", folder + "/probe"], cwd=root, check=True)
        if subprocess.check_output(["git", "ls-files", "--", folder], cwd=root):
            raise RuntimeError("Found tracked private files")
    result = inventory(request)
    result["commit"] = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    dest = root / "local-runs"
    dest.mkdir(exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=dest, prefix="inventory-", suffix=".json",
                            delete=False, encoding="utf8") as output:
        json.dump(result, output, indent=2)
    count = sum(row["reader_candidate"] for row in result["models"])
    print(f"{count} candidate readers. Private inventory saved in local-runs.")
    if not count:
        raise SystemExit("No local completion models confirmed")
    return result


if __name__ == "__main__":
    main()
