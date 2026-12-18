from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch

from evaluation.v2 import pilot
from evaluation.v2.desktop_run import remaining


class DesktopRunTest(unittest.TestCase):
    def test_only_skip_matching_complete_results(self):
        model = dict(reader_candidate=True, digest="abc", tag="a")
        info = dict(commit="x", version="1", models=[
            model, dict(model, tag="alias"), dict(model, reader_candidate=False,
                                                  tag="remote", digest="xyz")])
        with TemporaryDirectory() as tmp, patch.object(pilot, "ROOT", Path(tmp)), \
                patch.object(pilot, "inventory", return_value=info), \
                patch.object(pilot, "read", return_value=dict(answer="Unknown", finish="stop")):
            root = Path(tmp) / "local-runs"
            root.mkdir()
            data = pilot.DATA.read_bytes()
            self.assertEqual(remaining(info, root, data), ["a"])
            pilot.execute_reader(model, info)
            self.assertEqual(remaining(info, root, data), [])
            self.assertEqual(remaining(dict(info, commit="y"), root, data), ["a"])
            path, = root.glob("*.jsonl")
            path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])
            self.assertEqual(remaining(info, root, data), ["a"])

    def test_resume_only_compatible_prefix_and_keep_legacy_separate(self):
        model = dict(reader_candidate=True, digest="abc", tag="a")
        info = dict(commit="x", version="1", models=[model], think=False)
        with TemporaryDirectory() as tmp, patch.object(pilot, "ROOT", Path(tmp).resolve()), \
                patch.object(pilot, "inventory", return_value=info), \
                patch.object(pilot, "read", return_value=dict(answer="unknown", finish="stop")) as reader:
            root = pilot.ROOT / "local-runs"
            root.mkdir()
            pilot.execute_reader(model, info)
            path, = (root/"direct").glob("*.jsonl")
            prefix = path.read_bytes().splitlines(keepends=True)[:9]
            path.write_bytes(b"".join(prefix))
            reader.reset_mock()
            pilot.execute_reader(model, info)
            self.assertEqual(reader.call_count, 16)
            self.assertEqual(path.read_bytes(), b"".join(prefix))
            pilot.execute_reader(model, info)
            self.assertEqual(reader.call_count, 16)
            pilot.execute_reader(model, dict(info, version="other"))
            self.assertEqual(reader.call_count, 40)
            self.assertEqual(remaining(info, root, pilot.DATA.read_bytes()), ["a"])
