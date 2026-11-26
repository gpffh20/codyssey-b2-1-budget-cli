from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
from typing import Any, TextIO

from budget_app.models import BudgetError, Transaction


def _read_json_lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise BudgetError(f"{path.name}의 {line_number}번째 줄은 JSON 객체여야 합니다.", "저장 파일을 확인하세요.")
                yield record
            except json.JSONDecodeError as error:
                raise BudgetError(
                    f"{path.name}의 {line_number}번째 줄이 올바른 JSON이 아닙니다.",
                    "손상된 줄을 백업한 뒤 수정하세요.",
                ) from error


@contextmanager
def atomic_writer(path: Path) -> Iterator[TextIO]:
    """Publish a complete file only after the write succeeds."""
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class JsonlStore:
    def __init__(self, data_dir: Path, filename: str) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / filename
        self.path.touch(exist_ok=True)

    def append(self, data: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(data, ensure_ascii=False) + "\n")

    def rewrite(self, records: Iterator[dict[str, Any]]) -> None:
        with atomic_writer(self.path) as stream:
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")


class TransactionRepository(JsonlStore):
    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir, "transactions.jsonl")

    def add(self, transaction: Transaction) -> None:
        self.append(transaction.to_dict())

    def iter_all(self) -> Iterator[Transaction]:
        for record in _read_json_lines(self.path):
            yield Transaction.from_dict(record)

    def get(self, transaction_id: str) -> Transaction | None:
        return next((item for item in self.iter_all() if item.id == transaction_id), None)

    def next_id(self) -> str:
        highest = 0
        for transaction in self.iter_all():
            if transaction.id.startswith("TX-") and transaction.id[3:].isdigit():
                highest = max(highest, int(transaction.id[3:]))
        return f"TX-{highest + 1:06d}"

    def update(self, replacement: Transaction) -> bool:
        found = False

        def records() -> Iterator[dict[str, Any]]:
            nonlocal found
            for transaction in self.iter_all():
                if transaction.id == replacement.id:
                    found = True
                    yield replacement.to_dict()
                else:
                    yield transaction.to_dict()

        self.rewrite(records())
        return found

    def delete(self, transaction_id: str) -> bool:
        found = False

        def records() -> Iterator[dict[str, Any]]:
            nonlocal found
            for transaction in self.iter_all():
                if transaction.id == transaction_id:
                    found = True
                    continue
                yield transaction.to_dict()

        self.rewrite(records())
        return found


class CategoryStore(JsonlStore):
    DEFAULTS = ("food", "transport", "housing", "salary", "leisure", "other")

    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir, "categories.jsonl")
        if self.path.stat().st_size == 0:
            for name in self.DEFAULTS:
                self.append({"name": name})

    def list(self) -> list[str]:
        return [str(record["name"]) for record in _read_json_lines(self.path)]

    def contains(self, name: str) -> bool:
        return name in self.list()

    def add_category(self, name: str) -> bool:
        if self.contains(name):
            return False
        self.append({"name": name})
        return True

    def remove_category(self, name: str) -> bool:
        categories = self.list()
        if name not in categories:
            return False
        self.rewrite(iter({"name": item} for item in categories if item != name))
        return True


class BudgetStore(JsonlStore):
    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir, "budgets.jsonl")

    def get(self, month: str) -> int | None:
        value = None
        for record in _read_json_lines(self.path):
            if record["month"] == month:
                value = int(record["amount"])
        return value

    def list(self) -> list[tuple[str, int]]:
        latest: dict[str, int] = {}
        for record in _read_json_lines(self.path):
            latest[str(record["month"])] = int(record["amount"])
        return sorted(latest.items())

    def set(self, month: str, amount: int) -> None:
        existing = {saved_month: saved_amount for saved_month, saved_amount in self.list()}
        existing[month] = amount
        self.rewrite(iter({"month": key, "amount": value} for key, value in sorted(existing.items())))
