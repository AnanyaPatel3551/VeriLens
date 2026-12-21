"""Check evaluation inputs without running models or scoring draft cases."""

import json
from pathlib import Path

import pytest

DATASETS = Path(__file__).resolve().parents[1] / "evals" / "datasets"
VERDICTS = {"supported", "disputed", "unverified"}


def validate_datasets(directory: Path) -> list[str]:
    """Return unique case IDs after basic split and label checks."""
    ids: list[str] = []
    for path in sorted(directory.glob("*.json")):
        dataset = json.loads(path.read_text(encoding="utf-8"))
        split = dataset["split"]
        if split not in {"development", "held_out"} or path.stem != split:
            raise ValueError("Unexpected dataset split")
        if not dataset["version"].strip() or not dataset["cases"]:
            raise ValueError("Each dataset needs a version and cases")
        for case in dataset["cases"]:
            case_id = case["id"].strip()
            if not case_id or case_id in ids:
                raise ValueError("Missing or duplicate case ID")
            ids.append(case_id)
            if not case["question"].strip() or not case["criteria"].strip():
                raise ValueError("Missing question or criteria")
            references = case["references"]
            if (
                not isinstance(references, list)
                or not references
                or not all(isinstance(ref, str) and ref.strip() for ref in references)
            ):
                raise ValueError("Missing reference")
            label = case["human_verdict"]
            if label is None and split == "development":
                continue
            if label not in VERDICTS:
                raise ValueError("Missing or invalid human verdict")
    return ids


def test_development_cases() -> None:
    assert (DATASETS / "development.json").is_file()
    assert validate_datasets(DATASETS)


def write_fixture(directory: Path, split: str, **changes: object) -> None:
    # Synthetic metadata only. Never assign labels to real cases in a test.
    case = {
        "id": "fixture",
        "question": "Fixture question",
        "criteria": "Fixture criteria",
        "references": ["https://example.org/"],
        "human_verdict": None,
        **changes,
    }
    dataset = {"version": "fixture", "split": split, "cases": [case]}
    (directory / f"{split}.json").write_text(json.dumps(dataset), encoding="utf-8")


@pytest.mark.parametrize(
    ("split", "changes", "error"),
    [
        ("held_out", {}, "human verdict"),
        ("development", {"human_verdict": "unknown"}, "human verdict"),
        ("training", {}, "dataset split"),
        ("development", {"references": [" "]}, "reference"),
        ("development", {"question": ""}, "question"),
    ],
)
def test_invalid_dataset(
    tmp_path: Path, split: str, changes: dict[str, object], error: str
) -> None:
    write_fixture(tmp_path, split, **changes)
    with pytest.raises(ValueError, match=error):
        validate_datasets(tmp_path)


def test_duplicate_case_across_splits(tmp_path: Path) -> None:
    write_fixture(tmp_path, "development")
    write_fixture(tmp_path, "held_out", human_verdict="supported")
    with pytest.raises(ValueError, match="duplicate case ID"):
        validate_datasets(tmp_path)
