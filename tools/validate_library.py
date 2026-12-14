"""Validate Roadmap library releases using Python's standard library."""

import argparse
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
IMAGE = re.compile(r"assets/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.(?:png|jpe?g|gif|webp|avif|svg)", re.I)
MAX_LESSON = 2 * 1024 * 1024
MAX_INDEX = 128 * 1024
MAX_IMAGE = 8 * 1024 * 1024
MAX_DEPTH = 8
MAX_SECTIONS = 200
MAX_BLOCKS = 1000


def parse_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"invalid JSON number {value!r}")


def read_json(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"JSON exceeds {limit} bytes")
    return json.loads(data.decode("utf-8"), object_pairs_hook=parse_object, parse_constant=invalid_constant)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def valid_slug(value):
    return isinstance(value, str) and len(value) <= 80 and SLUG.fullmatch(value) is not None


def image_has_format(path):
    with path.open("rb") as stream:
        prefix = stream.read(4096)
    extension = path.suffix.lower()
    if extension == ".png":
        return prefix.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {".jpg", ".jpeg"}:
        return prefix.startswith(b"\xff\xd8\xff")
    if extension == ".gif":
        return prefix.startswith((b"GIF87a", b"GIF89a"))
    if extension == ".webp":
        return prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP"
    if extension == ".avif":
        return prefix[4:8] == b"ftyp" and (b"avif" in prefix[8:64] or b"avis" in prefix[8:64])
    return re.search(rb"<svg(?:\s|/?>)", prefix) is not None


class Validator:
    def __init__(self, root):
        self.root = root.resolve()
        self.errors = []
        self.releases = {}

    def issue(self, path, message, context=""):
        self.errors.append(f"{path.relative_to(self.root).as_posix()}{' [' + context + ']' if context else ''}: {message}")

    def json(self, path, limit, context=""):
        try:
            return read_json(path, limit)
        except (OSError, ValueError, RecursionError) as error:
            self.issue(path, str(error), context)
            return None

    def exact_path(self, path, *, optional=False, boundary=None):
        relative = path.relative_to(self.root)
        current = self.root
        boundary = self.root if boundary is None else boundary
        boundary_root = boundary.resolve()
        for depth, part in enumerate(relative.parts, 1):
            if not current.is_dir():
                raise ValueError(f"not a directory: {current.relative_to(self.root)}")
            names = {node.name: node for node in current.iterdir()}
            if part not in names:
                equivalent = next((name for name in names if name.casefold() == part.casefold()), None)
                if equivalent is not None:
                    raise ValueError(f"wrong filename case for {relative.as_posix()}: expected {part!r}, found {equivalent!r}")
                if optional and depth == len(relative.parts):
                    return None
                name = path.relative_to(boundary).as_posix()
                full_name = relative.as_posix()
                raise ValueError(f"missing {name} ({full_name})" if name != full_name else f"missing {full_name}")
            current = names[part]
            target = current.resolve()
            if not target.is_relative_to(self.root):
                raise ValueError(f"path escapes content root: {relative}")
            if current.is_relative_to(boundary) and not target.is_relative_to(boundary_root):
                raise ValueError(f"path escapes release: {relative}")
        return current

    def exact(self, base, relative):
        path = base / relative
        current = self.exact_path(path, boundary=base)
        if not current.is_file():
            raise ValueError(f"not a regular file: {path.relative_to(self.root)}")
        return current

    def optional_directory(self, path):
        try:
            actual = self.exact_path(path, optional=True)
            if actual is not None and not actual.is_dir():
                raise ValueError("not a directory")
            return actual
        except (OSError, ValueError) as error:
            self.issue(path, str(error))
            return None

    def topic_ids(self):
        source = self.root / "index.html"
        try:
            text = self.exact(self.root, source.name).read_text(encoding="utf-8")
            data = re.search(r"^const DATA = \[\n([\s\S]*?)^\];", text, re.M)
            if not data:
                raise ValueError("DATA declaration was not found")
            lines = re.findall(r"^\s*\{\s*id\s*:.*$", data[1], re.M)
            ids = [re.match(r'\s*\{\s*id\s*:\s*"([a-z0-9-]+)"', line) for line in lines]
            if not ids or any(match is None or not valid_slug(match[1]) for match in ids):
                raise ValueError("unrecognized or empty DATA topic declarations")
            names = {match[1] for match in ids}
            if len(names) != len(ids):
                raise ValueError("duplicate IDs in DATA")
            return names
        except (OSError, ValueError) as error:
            self.issue(source, str(error))
            return set()

    def index(self, file, topics):
        try:
            exact = self.exact(file.parent, file.name)
        except (OSError, ValueError) as error:
            self.issue(file, str(error))
            return None
        data = self.json(exact, MAX_INDEX)
        if not isinstance(data, dict) or set(data) != {"schemaVersion", "release", "lessons"} or (
            type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1
            or not valid_slug(data["release"]) or not isinstance(data["lessons"], dict)
        ):
            self.issue(file, "expected schemaVersion: 1, release slug and lessons object")
            return None
        for topic, title in data["lessons"].items():
            if topic not in topics or not nonempty(title):
                self.issue(file, "unknown topic ID or empty title", topic)
        return data

    def image(self, block, base):
        source = block.get("src")
        if not isinstance(source, str) or not IMAGE.fullmatch(source):
            raise ValueError("image src must be an allowed assets/ path and extension")
        alt = block.get("alt", "")
        decorative = block.get("decorative", False)
        if not isinstance(decorative, bool) or not isinstance(alt, str):
            raise ValueError("decorative must be boolean and alt must be text")
        if decorative and alt:
            raise ValueError("decorative images require empty alt")
        if not decorative and (not re.search(r"[^\W\d_]{3}", alt) or alt.strip().lower() in
                               {"image", "picture", "photo", "img", "картинка", "рисунок", "фото", "иллюстрация", "изображение"}):
            raise ValueError("informative image requires descriptive alt")
        image = self.exact(base, source)
        if image.stat().st_size > MAX_IMAGE or not image_has_format(image):
            raise ValueError("image exceeds size limit or does not match the advertised format")
        if "caption" in block and not nonempty(block["caption"]):
            raise ValueError("image caption must be nonempty text")

    def block(self, value, base, references):
        if not isinstance(value, dict) or not isinstance(value.get("type"), str):
            raise ValueError("block requires a type")
        kind = value["type"]
        allowed = {
            "text": {"text"}, "list": {"items", "ordered"}, "code": {"language", "code"},
            "table": {"columns", "rows", "caption"}, "image": {"src", "alt", "caption", "decorative"},
            "question": {"prompt", "answer"}, "related": {"ids"}, "links": {"items"}, "sources": {"items"},
        }
        if kind not in allowed or set(value) - allowed[kind] - {"type"}:
            raise ValueError(f"unsupported block or field for {kind!r}")
        if kind == "text" and not nonempty(value.get("text")):
            raise ValueError("text block requires nonempty text")
        if kind == "list" and (not isinstance(value.get("items"), list) or not value["items"] or
                               not all(map(nonempty, value["items"])) or not isinstance(value.get("ordered", False), bool)):
            raise ValueError("list requires nonempty string items and an optional boolean ordered")
        if kind == "question" and not all(nonempty(value.get(key)) for key in ("prompt", "answer")):
            raise ValueError("question requires nonempty prompt and answer")
        if kind == "code" and (not nonempty(value.get("language")) or not nonempty(value.get("code"))):
            raise ValueError("code requires a language and code text")
        if kind == "table":
            columns, rows = value.get("columns"), value.get("rows")
            if not isinstance(columns, list) or not columns or not all(map(nonempty, columns)):
                raise ValueError("table requires nonempty column labels")
            if not isinstance(rows, list) or not rows or any(
                not isinstance(row, list) or len(row) != len(columns) or not all(isinstance(cell, str) for cell in row)
                for row in rows
            ):
                raise ValueError("every table row must have exactly one string cell per column")
            if "caption" in value and not nonempty(value["caption"]):
                raise ValueError("table caption must be nonempty text")
        if kind == "image":
            self.image(value, base)
        if kind == "related":
            ids = value.get("ids")
            if not isinstance(ids, list) or not ids or not all(map(valid_slug, ids)) or len(ids) != len(set(ids)):
                raise ValueError("related.ids requires unique topic IDs")
            references.extend((topic, None) for topic in ids)
        if kind in {"links", "sources"}:
            items = value.get("items")
            if not isinstance(items, list) or not items:
                raise ValueError(f"{kind} requires a nonempty items array")
            for record in items:
                if not isinstance(record, dict) or not nonempty(record.get("label")):
                    raise ValueError(f"{kind} item requires a label")
                if kind == "links":
                    if set(record) - {"label", "topicId", "sectionId"} or not valid_slug(record.get("topicId")) or (
                        "sectionId" in record and not valid_slug(record["sectionId"])
                    ):
                        raise ValueError("internal link requires topicId and optional sectionId slugs")
                    references.append((record["topicId"], record.get("sectionId")))
                else:
                    url = record.get("url")
                    parsed = urlsplit(url) if isinstance(url, str) else None
                    if set(record) != {"label", "url"} or not parsed or parsed.scheme != "https" or not parsed.hostname:
                        raise ValueError("external sources require an absolute HTTPS URL")

    def lesson(self, path, topic, release, base):
        body = self.json(path, MAX_LESSON, topic)
        if not isinstance(body, dict) or set(body) != {"schemaVersion", "release", "topicId", "sections"} or (
            type(body["schemaVersion"]) is not int or body["schemaVersion"] != 1 or body["release"] != release
            or body["topicId"] != topic
        ):
            self.issue(path, "lesson schema version, topicId or release does not match manifest", topic)
            return set(), []
        seen, references = set(), []
        section_count = block_count = 0

        def visit(sections, depth, parent):
            nonlocal section_count, block_count
            if depth > MAX_DEPTH or not isinstance(sections, list) or not sections:
                self.issue(path, f"sections must be nonempty and at most {MAX_DEPTH} levels deep", parent)
                return
            for number, item in enumerate(sections, 1):
                section_count += 1
                if section_count > MAX_SECTIONS:
                    if section_count == MAX_SECTIONS + 1:
                        self.issue(path, f"more than {MAX_SECTIONS} sections", parent)
                    return
                context = f"{parent}, section #{number}"
                if not isinstance(item, dict) or set(item) - {"id", "title", "sections", "blocks"} or not valid_slug(item.get("id")):
                    self.issue(path, "invalid section or ID", context)
                    continue
                ident = item["id"]
                context = f"{parent}/{ident}"
                if ident in seen:
                    self.issue(path, "duplicate section ID", context)
                seen.add(ident)
                if not nonempty(item.get("title")):
                    self.issue(path, "section title must be nonempty", context)
                blocks = item.get("blocks", [])
                if not isinstance(blocks, list) or (not blocks and "sections" not in item):
                    self.issue(path, "section needs a blocks array or child sections", context)
                else:
                    for index, value in enumerate(blocks, 1):
                        block_count += 1
                        where = f"{context}, block #{index}"
                        if block_count > MAX_BLOCKS:
                            if block_count == MAX_BLOCKS + 1:
                                self.issue(path, f"more than {MAX_BLOCKS} blocks", where)
                            break
                        local_refs = []
                        try:
                            self.block(value, base, local_refs)
                        except (OSError, ValueError) as error:
                            self.issue(path, str(error), where)
                        references.extend((target, anchor, where) for target, anchor in local_refs)
                if "sections" in item:
                    visit(item["sections"], depth + 1, context)

        visit(body.get("sections"), 1, topic)
        return seen, references

    def release(self, index_path, data, base, topics):
        anchors, references = {}, []
        for topic in data["lessons"]:
            if topic not in topics:
                continue
            try:
                file = self.exact(base.parent, f'{data["release"]}/{topic}.json')
            except (OSError, ValueError) as error:
                self.issue(index_path, str(error), topic)
                continue
            anchors[topic], links = self.lesson(file, topic, data["release"], base)
            references.extend((file, target, anchor, where) for target, anchor, where in links)
        if base.is_dir():
            for file in (file for file in base.rglob("*") if file.is_file() and file.suffix.lower() == ".json"):
                if file.relative_to(base).as_posix() == "manifest.archive.json":
                    continue
                if file.parent != base or file.stem not in data["lessons"] or file.suffix != ".json":
                    self.issue(file, "unregistered lesson file")
        for file, target, anchor, where in references:
            if target not in topics or (anchor is not None and anchor not in anchors.get(target, set())):
                self.issue(file, f"unknown internal target {target}" + (f"/{anchor}" if anchor else ""), where)
        return anchors

    def library(self, directory, topics):
        index_path = directory / "manifest.json"
        data = self.index(index_path, topics)
        if not data:
            return {}, {}
        release_path = directory / "releases"
        releases = self.optional_directory(release_path)
        active = release_path / data["release"]
        published = {data["release"]: (index_path, data, active)}
        anchors = self.release(index_path, data, active, topics)
        if releases is not None:
            for child in releases.iterdir():
                if child.name == data["release"]:
                    if not child.is_dir():
                        self.issue(child, "active release must be a directory")
                    continue
                if child.name.casefold() == data["release"].casefold():
                    self.issue(child, f"wrong filename case for active release: expected {data['release']!r}")
                    continue
                old_index = child / "manifest.archive.json"
                if not child.is_dir():
                    self.issue(child, "inactive release requires manifest.archive.json")
                    continue
                old = self.index(old_index, topics)
                if old and old["release"] == child.name:
                    published[child.name] = (old_index, old, child)
                    self.release(old_index, old, child, topics)
                elif old:
                    self.issue(old_index, "archive release does not match its directory")
        for file in directory.iterdir():
            if file.is_file() and file.suffix.lower() == ".json" and file != index_path:
                self.issue(file, "unregistered lesson file outside a release")
        old_layout = directory / "lessons"
        if old_layout.is_dir():
            for file in old_layout.rglob("*"):
                if file.is_file() and file.suffix.lower() == ".json":
                    self.issue(file, "unregistered legacy lesson file outside a release")
        return anchors, published

    def run(self, demo=True):
        topics = self.topic_ids()
        library = self.root / "library"
        if not topics:
            return {}
        anchors, self.releases = self.library(library, topics)
        if demo and self.optional_directory(library / "demo") is not None:
            self.library(library / "demo", topics)
        return anchors


def release_files(root):
    return {
        path.relative_to(root).as_posix(): path
        for path in root.rglob("*")
        if path.is_file() and path.relative_to(root).as_posix() != "manifest.archive.json"
    }


def compare_published_releases(current, previous):
    for release in sorted(previous.releases.keys() - current.releases.keys()):
        old_index_path, _, old_root = previous.releases[release]
        if old_index_path.name == "manifest.archive.json":
            current.issue(current.root / old_root.relative_to(previous.root), "published archive missing", release)

    for release in sorted(current.releases.keys() & previous.releases.keys()):
        _, old_index, old_root = previous.releases[release]
        new_index_path, new_index, new_root = current.releases[release]
        if new_index != old_index:
            current.issue(new_index_path, "published release index changed; use a new release ID", release)
        try:
            old_files = release_files(old_root)
            new_files = release_files(new_root)
            for name in sorted(old_files.keys() - new_files.keys()):
                current.issue(new_root / name, "published path changed: file removed", release)
            for name in sorted(new_files.keys() - old_files.keys()):
                current.issue(new_files[name], "published path changed: file added; use a new release ID", release)
            for name in sorted(old_files.keys() & new_files.keys()):
                if new_files[name].read_bytes() != old_files[name].read_bytes():
                    current.issue(new_files[name], "published path changed: bytes differ; use a new release ID", release)
        except OSError as error:
            current.issue(new_index_path, f"cannot compare published release: {error}", release)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--anchor-baseline", type=Path, help="published project snapshot for stable anchors and release files")
    args = parser.parse_args(argv)
    validator = Validator(args.root)
    current = validator.run()
    if args.anchor_baseline:
        previous = Validator(args.anchor_baseline)
        known = previous.run(demo=False)
        validator.errors.extend("baseline: " + error for error in previous.errors)
        for topic, sections in known.items():
            for ident in sorted(sections - current.get(topic, set())):
                validator.issue(validator.root / "library/manifest.json", "published anchor missing", f"{topic}/{ident}")
        if not previous.errors and not validator.errors:
            compare_published_releases(validator, previous)
    if validator.errors:
        print("\n".join(validator.errors), file=sys.stderr)
        return 1
    print(f"Library validated: {len(current)} published lecture(s); demo checked if present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
