"""Run python -m src.data.ingest from the repository root to refresh UCI 275."""

import hashlib
import io
import json
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

import pandas as pd
import yaml

from . import validate
from .split import chronological_split

URL = "https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip"
CSV = Path("data/raw/hour.csv")
META = Path("artifacts/dataset_metadata.json")
SCHEMA = {
    "dteday": "string",
    **dict.fromkeys("temp atemp hum windspeed".split(), "floating"),
    **dict.fromkeys(
        "instant season yr mnth hr holiday weekday workingday weathersit casual registered cnt".split(),
        "integer",
    ),
}


def download() -> bytes:
    """Use the official UCI ZIP fallback to preserve original hour.csv bytes."""
    try:
        with urlopen(URL, timeout=30) as response:
            with ZipFile(io.BytesIO(response.read())) as archive:
                return archive.read("hour.csv")
    except (OSError, HTTPException, BadZipFile, KeyError) as exc:
        raise RuntimeError(f"Cannot acquire hour.csv from {URL}: {exc}") from exc


def main() -> None:
    """Validate before publishing the raw file, metadata and Markdown report."""
    config = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    raw = download()
    acquired = datetime.now(timezone.utc).isoformat()
    df = pd.read_csv(io.BytesIO(raw), encoding="utf-8")
    validate.validate_schema(df, SCHEMA)
    if set(df.columns) != set(SCHEMA):
        raise ValueError("Unexpected UCI columns")
    nulls = validate.missing_counts(df)
    duplicates = validate.duplicate_count(df)
    gaps = validate.missing_hours(df)
    data = config["data"]
    target = data["target"]
    blocked = data["leakage_exclusions"]
    features = df.columns.drop([target, *blocked]).tolist()
    validate.validate_features(features, ["instant", "casual", "registered", "cnt"])
    split = config["split"]
    parts = chronological_split(df, split["train"], split["val"], split["test"])
    metadata = dict(source=URL, acquired_utc=acquired, sha256=hashlib.sha256(raw).hexdigest(),
                    rows=len(df), columns=df.columns.tolist())
    y = df[target]
    summary = [
        f"Rows {len(df)}, columns {len(df.columns)}, nulls {sum(nulls.values())}, "
        f"duplicate rows {duplicates}, missing hours {len(gaps)}",
        f"{target} min {y.min()}, max {y.max()}, mean {y.mean()}, "
        f"median {y.median()}, zeros {int(y.eq(0).sum())}",
        f"Excluded from candidate predictors: {', '.join([*blocked, target])}",
        f"SHA-256 {metadata['sha256']}",
    ]
    boundaries = [
        f"{name} | {p.rows} | {p.start} | {p.end}"
        for name, p in zip(("Train", "Validation", "Test"), parts)
    ]
    report = [
        "# UCI Bike Sharing hourly dataset | DW-M001.2", "",
        f"Acquired {acquired} from [UCI 275]({URL}). The official ZIP is the",
        "fallback for unavailable ucimlrepo. The hash covers unmodified hour.csv bytes.",
        "Run `python -m src.data.ingest` from the project root to refresh the snapshot.", "",
        *[f"- {line}" for line in summary], "",
        "## Full schema", "", "Column | pandas dtype | Nulls", "--- | --- | ---:",
        *[f"{c} | {df[c].dtype} | {nulls[c]}" for c in df], "",
        "## Chronological partitions", "",
        "Train and validation sizes are rounded down independently. Test takes the remainder.",
        "Bounds are inclusive. Strictly increasing hours and unique source indices ensure",
        "disjoint partitions. All raw columns remain available for auditing.", "",
        "Partition | Rows | Start | End", "--- | ---: | --- | ---", *boundaries, "",
        "Candidate columns after leakage validation include " + ", ".join(features) + ".", "",
        "## Missing calendar hours", "",
        "Hourly labels across 2011 and 2012, without timezone conversion or imputation.",
        "Each entry is absent from the source. No rows were dropped or inserted.", "",
        "```text", *gaps.strftime("%Y-%m-%d %H:%M"), "```", "",
    ]
    CSV.parent.mkdir(parents=True, exist_ok=True)
    META.parent.mkdir(parents=True, exist_ok=True)
    CSV.write_bytes(raw)
    META.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    Path("docs/DATASET_REPORT.md").write_text("\n".join(report), encoding="utf-8")
    print(*summary, *boundaries, sep="\n")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, TypeError, OSError) as error:
        raise SystemExit(f"Ingestion failed: {error}") from error
