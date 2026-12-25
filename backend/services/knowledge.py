"""Load knowledge files (local folder or S3 prefix) into citable passages.

Supported files: .json (a list of {"machine_type", "guideline"}), .pdf, .md and .txt.
"""

import io
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Iterator

from backend.services.chunking import chunk_pages

SUPPORTED = (".json", ".pdf", ".md", ".txt")


@dataclass(frozen=True)
class Passage:
    text: str
    source: str  # shown to the user as the citation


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


def _to_passages(pages: list[str], name: str, paged: bool) -> list[Passage]:
    passages = []
    for chunk in chunk_pages(pages):
        source = f"{name} p.{chunk.page}" if paged else name
        passages.append(Passage(chunk.text, source + (f", section {chunk.section}" if chunk.section else "")))
    return passages


def parse_pdf(data: bytes, name: str) -> list[Passage]:
    from pypdf import PdfReader

    pages = [page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages]
    if not any(page.strip() for page in pages):
        raise ValueError("no text layer; run OCR on it first")
    return _to_passages(pages, name, paged=True)


def parse_text(data: bytes, name: str) -> list[Passage]:
    return _to_passages([data.decode("utf-8-sig")], name, paged=False)


PARSERS = {".json": parse_guidelines, ".pdf": parse_pdf, ".md": parse_text, ".txt": parse_text}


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
            passages += PARSERS[Path(name).suffix.lower()](data, name)
        except Exception:
            # One bad upload shouldn't take the whole assistant down.
            logging.exception("Skipping unreadable knowledge file %s", name)
    if not passages:
        raise ValueError(f"No usable knowledge files in {source}")
    logging.info("Loaded %d passages from %s", len(passages), source)
    return passages
