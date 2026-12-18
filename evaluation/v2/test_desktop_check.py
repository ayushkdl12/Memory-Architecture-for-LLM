import unittest
from evaluation.v2.desktop_check import inventory


class DesktopTest(unittest.TestCase):
    def test_reader_selection(self):
        tags = ["local", "embed", "unknown", "remote", "x:cloud"]

        def api(path, body=None):
            if path == "version":
                return {"version": "test"}
            if path == "tags":
                return {"models": [dict(name=t, digest=t) for t in tags]}
            return {"embed": {"capabilities": ["embedding"]}, "unknown": {},
                    "remote": {"remote_host": "example", "capabilities": ["completion"]}
                    }.get(body["model"], {"capabilities": ["completion"]})

        rows = inventory(api)["models"]
        self.assertEqual([r["tag"] for r in rows if r["reader_candidate"]], ["local"])
