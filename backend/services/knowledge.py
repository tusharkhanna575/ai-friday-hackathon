"""Load knowledge files (local folder or S3 prefix) into citable passages.

Supported files: .json (a list of {"machine_type", "guideline"}) and .pdf.
"""

import io
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

MAX_PASSAGE_CHARS = 1000
SUPPORTED = (".json", ".pdf")


@dataclass(frozen=True)
class Passage:
    text: str
    source: str  # shown to the user as the citation


_SECTION = re.compile(r"^\d+\.\s+\S")
_TIER = re.compile(r"^[LMH]\s*->\s*\S")
_BULLET = re.compile(r"^[^\w\s'\"(]\s*(?=[A-Z])")


def parse_guidelines(data: bytes, name: str) -> list[Passage]:
    passages = []
    for number, item in enumerate(json.loads(data.decode("utf-8-sig")), start=1):
        guideline = (item.get("guideline") or "").strip()
        if not guideline:
            continue
        machine = (item.get("machine_type") or "general").strip()
        prefix = "" if machine.lower() == "general" else f"{machine}: "
        passages.append(Passage(prefix + guideline, f"{name} #{number}"))
    return passages


def _split_long(text: str) -> list[str]:
    """Break unstructured text at sentence ends so no passage gets huge."""
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if current and len(current) + len(sentence) > MAX_PASSAGE_CHARS:
            parts.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return parts + [current] if current else parts


def split_manual(pages: list[str], name: str) -> list[Passage]:
    """One passage per bullet, machine tier or section intro.

    Fixed-size chunks cut definitions in half and separate a tier's facts from
    its name. The manual is already structured, so split on that structure and
    prefix each passage with its section title.
    """
    passages: list[Passage] = []
    section, buffer, start_page = "", [], 1

    def flush():
        body = " ".join(" ".join(buffer).split())
        if body:
            title = re.sub(r"^\d+\.\s+", "", section)
            label = f"{name} p.{start_page}" + (f", section {section}" if section else "")
            for part in _split_long(body):
                passages.append(Passage(f"{title}: {part}" if title else part, label))
        buffer.clear()

    for page_number, page in enumerate(pages, start=1):
        for raw in page.splitlines():
            line = raw.strip()
            if not line:
                continue
            if _SECTION.match(line):
                flush()
                section = line
                continue
            if _TIER.match(line) or _BULLET.match(line):
                flush()
                line = _BULLET.sub("", line)
            if not buffer:
                start_page = page_number
            buffer.append(line)
    flush()
    return passages


def parse_pdf(data: bytes, name: str) -> list[Passage]:
    from pypdf import PdfReader

    return split_manual([page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages], name)


def _read_local(folder: str) -> Iterator[tuple[str, bytes]]:
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"KNOWLEDGE_SOURCE folder not found: {folder}")
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in SUPPORTED:
            yield path.name, path.read_bytes()


def _read_s3(uri: str) -> Iterator[tuple[str, bytes]]:
    import boto3

    bucket, _, prefix = uri.removeprefix("s3://").partition("/")
    s3 = boto3.client("s3")
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            if key.lower().endswith(SUPPORTED):
                yield key.rsplit("/", 1)[-1], s3.get_object(Bucket=bucket, Key=key)["Body"].read()


def load_passages(source: str) -> list[Passage]:
    """source: a local folder, or s3://bucket/prefix (standard AWS credentials)."""
    passages: list[Passage] = []
    for name, data in _read_s3(source) if source.startswith("s3://") else _read_local(source):
        try:
            parse = parse_pdf if name.lower().endswith(".pdf") else parse_guidelines
            passages += parse(data, name)
        except Exception:
            # One bad upload shouldn't take the whole assistant down.
            logging.exception("Skipping unreadable knowledge file %s", name)
    if not passages:
        raise ValueError(f"No usable .json or .pdf knowledge files in {source}")
    logging.info("Loaded %d passages from %s", len(passages), source)
    return passages
