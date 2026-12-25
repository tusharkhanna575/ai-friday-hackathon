"""Machine sensor logs: the bundled sample, or the last uploaded CSV."""

import io
import os
import tempfile
from functools import lru_cache
from pathlib import Path

import pandas as pd

from backend.settings import ROOT

SAMPLE = ROOT / "backend" / "data" / "logs.csv"
COLUMNS = {
    "UDI": "machine_id",
    "Air temperature [K]": "air_temp",
    "Process temperature [K]": "process_temp",
    "Rotational speed [rpm]": "rpm",
    "Torque [Nm]": "torque",
    "Tool wear [min]": "tool_wear",
    "Machine failure": "failure",
    "Target": "failure",
}


def parse_logs(source) -> pd.DataFrame:
    """Read a log CSV, rename columns and check it. Raises ValueError with a readable reason."""
    try:
        df = pd.read_csv(source, encoding="utf-8-sig")
    except (UnicodeDecodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as err:
        raise ValueError("Not a readable CSV file") from err
    df.columns = [str(c).strip() for c in df.columns]
    df = df.rename(columns=COLUMNS)
    if df.columns.duplicated().any():
        raise ValueError("Duplicate columns")
    required = list(dict.fromkeys(COLUMNS.values()))
    missing = [c for c in required if c not in df.columns]
    if missing:
        names = {v: k for k, v in reversed(COLUMNS.items())}
        raise ValueError("Missing columns: " + ", ".join(names[c] for c in missing))
    if df.empty:
        raise ValueError("The file has no rows")
    numbers = df[required].apply(pd.to_numeric, errors="coerce")
    bad = [c for c in required if numbers[c].isna().any()]
    if bad:
        raise ValueError("Missing or non-numeric values in: " + ", ".join(bad))
    df[required] = numbers
    return df


@lru_cache(maxsize=2)
def _parse_cached(path: Path, modified_ns: int, size: int) -> pd.DataFrame:
    return parse_logs(path)


def _load(path: Path) -> pd.DataFrame:
    """Parsed once per file version. Returns a copy, so callers can add columns."""
    info = path.stat()
    return _parse_cached(path, info.st_mtime_ns, info.st_size).copy()


def load_sample() -> pd.DataFrame:
    return _load(SAMPLE)


def load_logs(data_dir: Path) -> pd.DataFrame:
    uploaded = data_dir / "logs.csv"
    return _load(uploaded if uploaded.exists() else SAMPLE)


def save_logs(data_dir: Path, content: bytes) -> int:
    """Validate, then replace the active logs in one step. Returns the row count."""
    rows = len(parse_logs(io.BytesIO(content)))
    data_dir.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=data_dir, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(content)
        os.replace(temporary, data_dir / "logs.csv")
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return rows
