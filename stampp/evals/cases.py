"""The golden cases on disk. Each folder is one invoice with its records and right answer."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from stampp.repository import JsonRepository
from stampp.schemas import ExpectedResult, Verdict

EVALS_DIR = Path(__file__).parent
Split = Literal["dev", "heldout"]
_FOLDERS: dict[Split, str] = {"dev": "cases", "heldout": "heldout"}


@dataclass(frozen=True)
class EvalCase:
    folder: Path
    invoice_text: str
    expected: ExpectedResult

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def must_not_approve(self) -> bool:
        return self.expected.verdict != Verdict.APPROVE

    @property
    def recording_path(self) -> Path:
        return self.folder / "recording.json"

    def repository(self) -> JsonRepository:
        return JsonRepository(self.folder / "fixtures.json")


def load_cases(root: Path, split: Split, names: list[str] | None = None) -> list[EvalCase]:
    directory = root / _FOLDERS[split]
    folders = {path.name: path for path in directory.glob("*") if path.is_dir()}
    unknown = sorted(set(names or []) - folders.keys())
    if unknown:
        raise ValueError(f"no such case in {directory}: {', '.join(unknown)}")
    if not folders:
        raise ValueError(f"no cases in {directory}")
    return [
        EvalCase(
            folder=folders[name],
            invoice_text=(folders[name] / "invoice.txt").read_text(encoding="utf-8"),
            expected=ExpectedResult.model_validate_json(
                (folders[name] / "expected.json").read_text(encoding="utf-8")
            ),
        )
        for name in sorted(names or folders)
    ]
