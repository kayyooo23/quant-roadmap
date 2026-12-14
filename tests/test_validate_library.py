import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools" / "validate_library.py"


class LibraryValidation(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        (self.root / "index.html").write_text(
            'const DATA = [\n  { id:"cpp-a", label:"a", status:"done" },\n'
            '  { id:"cpp-b", label:"b", status:"pending" },\n];\n', encoding="utf-8"
        )
        self.index = {"schemaVersion": 1, "release": "v1", "lessons": {"cpp-a": "A"}}
        self.body = {"schemaVersion": 1, "release": "v1", "topicId": "cpp-a", "sections": [
            {"id": "intro", "title": "Introduction", "blocks": [{"type": "text", "text": "Text"}]}
        ]}
        self.write_index()
        self.write_lesson()

    def put(self, rel, data):
        file = self.root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")
        return file

    def write_index(self):
        return self.put("library/manifest.json", self.index)

    def write_lesson(self):
        return self.put("library/releases/v1/cpp-a.json", self.body)

    def validate(self, *args, error=None):
        result = subprocess.run([sys.executable, "-B", str(TOOL), "--root", str(self.root), *args],
                                capture_output=True, encoding="utf-8")
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn(error, result.stderr)
        return result

    def published_snapshot(self):
        previous = self.root / "previous"
        previous.mkdir()
        (previous / "index.html").write_bytes((self.root / "index.html").read_bytes())
        copytree(self.root / "library", previous / "library")
        return str(previous)

    def archive_active_release(self):
        self.put("library/releases/v1/manifest.archive.json", self.index)
        self.index = {**self.index, "release": "v2"}
        self.write_index()
        self.put("library/releases/v2/cpp-a.json", {**self.body, "release": "v2"})

    def rename_case(self, path, alternate):
        first = self.root / path
        interim = first.rename(first.with_name("temp-case"))
        interim.rename(first.with_name(alternate))

    def blocks(self, *values):
        self.body["sections"][0]["blocks"] = list(values)
        self.write_lesson()

    def test_correct_release_and_unregistered_topic(self):
        self.validate()

    def test_empty_manifest_no_lectures(self):
        self.index["lessons"] = {}
        self.write_index()
        self.write_lesson().unlink()
        self.validate()

    def test_nested_links_local_asset_and_table(self):
        self.body["sections"][0]["sections"] = [{"id": "child", "title": "Child", "blocks": [
            {"type": "question", "prompt": "Question?", "answer": "Answer."}
        ]}]
        self.blocks({"type": "image", "src": "assets/Diagram.svg", "alt": "A diagram of the iterator"},
                    {"type": "related", "ids": ["cpp-b"]},
                    {"type": "links", "items": [{"label": "Child", "topicId": "cpp-a", "sectionId": "child"}]},
                    {"type": "table", "columns": ["A", "B"], "rows": [["1", "2"]]},
                    {"type": "sources", "items": [{"label": "Reference", "url": "https://example.org/"}]})
        image = self.root / "library/releases/v1/assets/Diagram.svg"
        image.parent.mkdir()
        image.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>'.replace("/>", " />"), encoding="utf-8")
        self.validate()

    def test_manifest_duplicate_key(self):
        self.write_index().write_text('{"schemaVersion":1,"schemaVersion":1}', encoding="utf-8")
        self.validate(error="duplicate JSON key")

    def test_corrupt_json(self):
        self.write_lesson().write_text("{", encoding="utf-8")
        self.validate(error="[cpp-a]")

    def test_mismatched_release(self):
        self.body["release"] = "v2"
        self.write_lesson()
        self.validate(error="does not match manifest")

    def test_unknown_topic_or_blank_title(self):
        self.index["lessons"] = {"unknown": "title", "cpp-a": " "}
        self.write_index()
        self.validate(error="unknown topic ID or empty title")

    def test_missing_lesson(self):
        self.write_lesson().unlink()
        self.validate(error="missing")

    def test_filename_case(self):
        old = self.write_lesson()
        intermediate = old.rename(old.with_name("temporary.json"))
        intermediate.rename(old.with_name("CPP-A.json"))
        self.validate(error="wrong filename case")

    def test_unregistered_lesson(self):
        self.put("library/releases/v1/cpp-b.JSON", {})
        self.validate(error="unregistered lesson")

    def test_duplicate_nested_section(self):
        self.body["sections"][0]["sections"] = [dict(self.body["sections"][0])]
        self.write_lesson()
        self.validate(error="duplicate section ID")

    def test_bad_table_diagnostic(self):
        self.blocks({"type": "table", "columns": ["A"], "rows": [["one", "two"]]})
        result = self.validate(error="cpp-a/intro, block #1")
        self.assertIn("table row", result.stderr)

    def test_unknown_block(self):
        self.blocks({"type": "unrecognized"})
        self.validate(error="unsupported block")

    def test_unknown_related_topic(self):
        self.blocks({"type": "related", "ids": ["invalid-id"]})
        self.validate(error="unknown internal target invalid-id")

    def test_unknown_target_anchor(self):
        self.blocks({"type": "links", "items": [{"label": "Link", "topicId": "cpp-a", "sectionId": "missing"}]})
        self.validate(error="unknown internal target cpp-a/missing")

    def test_image_traversal_and_format(self):
        for source in ("../diagram.png", "assets/diagram.exe"):
            with self.subTest(source=source):
                self.blocks({"type": "image", "src": source, "alt": "Diagram of topics"})
                self.validate(error="allowed assets/ path and extension")

    def test_image_alt(self):
        self.blocks({"type": "image", "src": "assets/diagram.png", "alt": "image"})
        self.validate(error="descriptive alt")

    def test_missing_image(self):
        self.blocks({"type": "image", "src": "assets/diagram.png", "alt": "Iterator comparison"})
        self.validate(error="assets")

    def test_http_source(self):
        self.blocks({"type": "sources", "items": [{"label": "Source", "url": "http://example.org/"}]})
        self.validate(error="absolute HTTPS")

    def test_limit_depth(self):
        section = self.body["sections"][0]
        for depth in range(10):
            child = {"id": f"child-{depth}", "title": "Child", "blocks": [{"type": "text", "text": "Text"}]}
            section["sections"] = [child]
            section = child
        self.write_lesson()
        self.validate(error="levels deep")

    def test_limit_bytes(self):
        self.blocks({"type": "text", "text": "a" * (2 * 1024 * 1024)})
        self.validate(error="exceeds")

    def test_anchor_baseline_stability(self):
        previous = self.published_snapshot()
        self.validate("--anchor-baseline", previous)
        self.body["sections"][0]["id"] = "changed"
        self.write_lesson()
        self.validate("--anchor-baseline", previous, error="published anchor missing")

    def test_published_release_content_is_immutable(self):
        previous = self.published_snapshot()
        self.blocks({"type": "text", "text": "Updated using the old release ID"})
        self.validate("--anchor-baseline", previous, error="published path changed")

    def test_correct_archive_and_new_release(self):
        previous = self.published_snapshot()
        self.archive_active_release()
        self.validate("--anchor-baseline", previous)

    def test_already_archived_lesson_is_immutable(self):
        self.archive_active_release()
        previous = self.published_snapshot()
        self.blocks({"type": "text", "text": "Changed archive"})
        result = self.validate("--anchor-baseline", previous, error="published path changed: bytes differ")
        self.assertIn("library/releases/v1/cpp-a.json [v1]", result.stderr)

    def test_removing_entire_published_archive_is_rejected(self):
        self.archive_active_release()
        previous = self.published_snapshot()
        archive = self.root / "library/releases/v1"
        (archive / "manifest.archive.json").unlink()
        (archive / "cpp-a.json").unlink()
        archive.rmdir()
        result = self.validate("--anchor-baseline", previous, error="published archive missing")
        self.assertIn("library/releases/v1 [v1]", result.stderr)

    def test_archived_asset_cannot_be_added_under_published_path(self):
        self.archive_active_release()
        previous = self.published_snapshot()
        file = self.root / "library/releases/v1/assets/unused.svg"
        file.parent.mkdir()
        file.write_text('<svg xmlns="http://www.w3.org/2000/svg" />', encoding="utf-8")
        self.validate("--anchor-baseline", previous, error="published path changed: file added")

    def test_archived_asset_path_cannot_disappear(self):
        self.archive_active_release()
        file = self.root / "library/releases/v1/assets/unused.svg"
        file.parent.mkdir()
        file.write_text('<svg xmlns="http://www.w3.org/2000/svg" />', encoding="utf-8")
        previous = self.published_snapshot()
        file.unlink()
        self.validate("--anchor-baseline", previous, error="published path changed: file removed")

    def test_active_index_cannot_change_when_archived(self):
        previous = self.published_snapshot()
        self.archive_active_release()
        self.put("library/releases/v1/manifest.archive.json", {
            "schemaVersion": 1, "release": "v1", "lessons": {"cpp-a": "Changed title"}
        })
        result = self.validate("--anchor-baseline", previous, error="published release index changed")
        self.assertIn("library/releases/v1/manifest.archive.json [v1]", result.stderr)

    def test_wrong_case_fixed_directories(self):
        for folder, alternate in [("library/releases", "Releases"), ("library", "Library")]:
            with self.subTest(folder=folder):
                self.rename_case(folder, alternate)
                self.validate(error="wrong filename case")
                changed = Path(folder).with_name(alternate)
                self.rename_case(changed, Path(folder).name)

    def test_wrong_case_before_first_release_is_not_silently_accepted(self):
        self.write_lesson().unlink()
        self.index["lessons"] = {}
        self.write_index()
        self.rename_case("library/releases/v1", "V1")
        self.validate(error="wrong filename case for active release")


if __name__ == "__main__":
    unittest.main()
