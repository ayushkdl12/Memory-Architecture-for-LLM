import unittest
from unittest.mock import Mock

from evaluation.v2.pilot import batch


class BatchTest(unittest.TestCase):
    info = {"models": [{"tag": name, "reader_candidate": name != "remote"}
                       for name in ("a", "b", "remote")]}

    def test_validate_before_generation(self):
        run = Mock()
        with self.assertRaises(SystemExit):
            batch(["a", "remote"], self.info, run)
        run.assert_not_called()

    def test_failure_preserves_other_readers_and_signals_error(self):
        run = Mock(side_effect=[TimeoutError(), None])
        with self.assertRaises(SystemExit) as error:
            batch(["a", "a", "b"], self.info, run)
        self.assertEqual(error.exception.code, 1)
        self.assertEqual([call.args[0]["tag"] for call in run.call_args_list], ["a", "b"])

    def test_complete_private_pilot(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from evaluation.v2 import pilot

        with TemporaryDirectory() as folder, patch.object(pilot, "ROOT", Path(folder)), \
                patch.object(pilot, "inventory", return_value=self.info), \
                patch.object(pilot, "read", return_value={"answer": "Unknown"}) as reader:
            (Path(folder) / "local-runs").mkdir()
            pilot.execute_reader(self.info["models"][0], dict(self.info, commit="test", version="test"))
            output, = (Path(folder) / "local-runs").glob("*.jsonl")
            rows = [json.loads(line) for line in output.read_bytes().splitlines()]
            self.assertEqual(reader.call_count, 24)
            self.assertEqual(rows[0]["commit"], "test")
            self.assertEqual(len({(r["case"], r["arm"]) for r in rows[1:-1]}), 24)
            self.assertEqual(rows[-1], {"complete": True})
