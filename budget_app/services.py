from __future__ import annotations

import calendar
import csv
from collections.abc import Callable, Iterator
from heapq import nlargest
from datetime import date
from pathlib import Path
from typing import Any

from budget_app.models import BudgetError, Transaction
from budget_app.storage import BudgetStore, CategoryStore, TransactionRepository, atomic_writer


class BudgetService:
    """Business rules for transactions, budgets, categories, and CSV transfer."""

    CSV_FIELDS = ("date", "type", "category", "amount", "memo", "tags")

    def __init__(self, data_dir: Path) -> None:
        self.transactions = TransactionRepository(data_dir)
        self.categories = CategoryStore(data_dir)
        self.budgets = BudgetStore(data_dir)

    @staticmethod
    def validate_date(value: str) -> str:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError(value)
            return value
        except ValueError as error:
            raise BudgetError("날짜 형식이 올바르지 않습니다.", "예: 2026-09-26") from error

    @staticmethod
    def validate_month(value: str) -> str:
        try:
            first_day = f"{value}-01"
            if date.fromisoformat(first_day).isoformat() != first_day:
                raise ValueError(value)
            return value
        except ValueError as error:
            raise BudgetError("월 형식이 올바르지 않습니다.", "예: 2026-09") from error

    @staticmethod
    def validate_type(value: str) -> str:
        if value not in {"income", "expense"}:
            raise BudgetError("type은 income 또는 expense여야 합니다.")
        return value

    @staticmethod
    def validate_amount(value: int | str) -> int:
        try:
            amount = int(value)
        except (TypeError, ValueError) as error:
            raise BudgetError("금액은 양의 정수여야 합니다.") from error
        if amount <= 0:
            raise BudgetError("금액은 0보다 커야 합니다.")
        return amount

    def validate_category(self, value: str) -> str:
        if not self.categories.contains(value):
            raise BudgetError(
                f"등록되지 않은 카테고리입니다: {value}",
                "category list로 목록을 확인하거나 category add로 추가하세요.",
            )
        return value

    def add_transaction(
        self,
        *,
        date_value: str,
        transaction_type: str,
        category: str,
        amount: int | str,
        memo: str = "",
        tags: str | tuple[str, ...] = (),
    ) -> Transaction:
        transaction = self._transaction(
            self.transactions.next_id(), date_value, transaction_type, category, amount, memo, tags
        )
        self.transactions.add(transaction)
        return transaction

    def _transaction(
        self, transaction_id: str, date_value: str, transaction_type: str,
        category: str, amount: int | str, memo: str, tags: str | tuple[str, ...],
    ) -> Transaction:
        parsed_tags = (
            tuple(tag.strip() for tag in tags.split(",") if tag.strip())
            if isinstance(tags, str)
            else tuple(tags)
        )
        return Transaction(
            id=transaction_id,
            type=self.validate_type(transaction_type),
            date=self.validate_date(date_value),
            amount=self.validate_amount(amount),
            category=self.validate_category(category),
            memo=memo.strip(),
            tags=parsed_tags,
        )

    def search(
        self,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        category: str | None = None,
        transaction_type: str | None = None,
        query: str | None = None,
        tag: str | None = None,
        limit: int | None = None,
    ) -> Iterator[Transaction]:
        if date_from is not None:
            date_from = self.validate_date(date_from)
        if date_to is not None:
            date_to = self.validate_date(date_to)
        if date_from and date_to and date_from > date_to:
            raise BudgetError("시작일이 종료일보다 늦습니다.", "--from과 --to를 확인하세요.")
        if transaction_type:
            transaction_type = self.validate_type(transaction_type)
        if limit is not None and limit <= 0:
            raise BudgetError("limit은 1 이상의 정수여야 합니다.")

        def matching() -> Iterator[Transaction]:
            for item in self.transactions.iter_all():
                if date_from and item.date < date_from or date_to and item.date > date_to:
                    continue
                if category and item.category != category:
                    continue
                if transaction_type and item.type != transaction_type:
                    continue
                if query and query.lower() not in item.memo.lower():
                    continue
                if tag and tag not in item.tags:
                    continue
                if before is None or sort_key(item) < before:
                    yield item

        def sort_key(item: Transaction) -> tuple[str, int]:
            return item.date, int(item.id.removeprefix("TX-"))

        # Bound memory even when older files contain backdated entries.
        before = None
        remaining = limit
        while remaining is None or remaining > 0:
            size = 256 if remaining is None else min(256, remaining)
            page = nlargest(size, matching(), key=sort_key)
            yield from page
            if len(page) < size:
                return
            before = sort_key(page[-1])
            if remaining is not None:
                remaining -= len(page)

    def summary(self, month: str, top: int) -> dict[str, Any]:
        month = self.validate_month(month)
        if top <= 0:
            raise BudgetError("top은 1 이상의 정수여야 합니다.")
        income = 0
        expense = 0
        categories: dict[str, int] = {}
        count = 0
        for item in self.transactions.iter_all():
            if not item.date.startswith(month):
                continue
            count += 1
            if item.type == "income":
                income += item.amount
            else:
                expense += item.amount
                categories[item.category] = categories.get(item.category, 0) + item.amount
        ranking = sorted(categories.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
        budget = self.budgets.get(month)
        return {
            "month": month,
            "count": count,
            "income": income,
            "expense": expense,
            "balance": income - expense,
            "top": ranking,
            "budget": budget,
            "usage": (expense / budget * 100) if budget else None,
        }

    def update_transaction(self, transaction_id: str, changes: dict[str, Any]) -> Transaction:
        current = self.transactions.get(transaction_id)
        if current is None:
            raise BudgetError(f"거래를 찾을 수 없습니다: {transaction_id}")
        data = current.to_dict()
        data.update({key: value for key, value in changes.items() if value is not None})
        replacement = self._transaction(
            current.id, data["date"], data["type"], data["category"],
            data["amount"], data["memo"], data["tags"],
        )
        self.transactions.update(replacement)
        return replacement

    def delete_transaction(self, transaction_id: str) -> None:
        if not self.transactions.delete(transaction_id):
            raise BudgetError(f"거래를 찾을 수 없습니다: {transaction_id}")

    def remove_category(self, name: str) -> None:
        if any(item.category == name for item in self.transactions.iter_all()):
            raise BudgetError(
                f"사용 중인 카테고리는 삭제할 수 없습니다: {name}",
                "해당 거래의 카테고리를 먼저 수정하세요.",
            )
        if not self.categories.remove_category(name):
            raise BudgetError(f"카테고리를 찾을 수 없습니다: {name}")

    def import_csv(
        self, path: Path, *, on_skip: Callable[[int, str], None] | None = None
    ) -> tuple[int, int]:
        imported = 0
        skipped = 0
        with path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream, restval="", strict=True)
            if not reader.fieldnames or not {"date", "type", "category", "amount"}.issubset(reader.fieldnames):
                raise BudgetError("CSV 필수 헤더가 없습니다.", "date,type,category,amount를 포함하세요.")

            def records() -> Iterator[dict[str, Any]]:
                nonlocal imported, skipped
                highest = 0
                for item in self.transactions.iter_all():
                    highest = max(highest, int(item.id.removeprefix("TX-")))
                    yield item.to_dict()
                for row in reader:
                    try:
                        if None in row:
                            raise BudgetError("헤더보다 열이 많습니다.")
                        item = self._transaction(
                            f"TX-{highest + 1:06d}", row["date"], row["type"], row["category"],
                            row["amount"], row.get("memo", ""), row.get("tags", ""),
                        )
                    except BudgetError as error:
                        if on_skip is not None:
                            on_skip(reader.line_num, str(error))
                        skipped += 1
                        continue
                    yield item.to_dict()
                    highest += 1
                    imported += 1

            self.transactions.rewrite(records())
        return imported, skipped

    def export_csv(
        self,
        path: Path,
        *,
        month: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> int:
        if (date_from is None) != (date_to is None):
            raise BudgetError("기간 내보내기에는 --from과 --to가 모두 필요합니다.")
        if month is None and date_from is None:
            raise BudgetError("export에는 --month 또는 --from/--to 조건이 필요합니다.")
        if date_from is not None and date_to is not None:
            date_from = self.validate_date(date_from)
            date_to = self.validate_date(date_to)
            if date_from > date_to:
                raise BudgetError("시작일이 종료일보다 늦습니다.")
        if month is not None:
            month = self.validate_month(month)
            year, month_number = map(int, month.split("-"))
            month_end = f"{month}-{calendar.monthrange(year, month_number)[1]:02d}"
            date_from = max(date_from or f"{month}-01", f"{month}-01")
            date_to = min(date_to or month_end, month_end)
        stores = (self.transactions, self.categories, self.budgets)
        if any(path.resolve() == store.path.resolve() for store in stores):
            raise BudgetError("저장 파일을 덮어쓸 수 없습니다.", "별도 CSV 경로를 지정하세요.")
        path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with atomic_writer(path) as stream:
            writer = csv.DictWriter(stream, fieldnames=self.CSV_FIELDS)
            writer.writeheader()
            if date_from > date_to:  # The month and date range do not overlap.
                return 0
            for item in self.search(date_from=date_from, date_to=date_to):
                data = item.to_dict()
                data.pop("id")
                data["tags"] = ",".join(item.tags)
                writer.writerow(data)
                count += 1
        return count
