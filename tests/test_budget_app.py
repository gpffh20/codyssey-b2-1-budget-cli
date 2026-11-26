from pathlib import Path
import tempfile
import unittest

from budget_app.models import BudgetError
from budget_app.services import BudgetService


class BudgetServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.service = BudgetService(Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_crud_search_and_summary(self) -> None:
        income = self.service.add_transaction(
            date_value="2026-09-01", transaction_type="income", category="salary", amount=3_000_000
        )
        expense = self.service.add_transaction(
            date_value="2026-09-02",
            transaction_type="expense",
            category="food",
            amount=15_000,
            memo="점심",
            tags="meal,work",
        )
        self.assertEqual([expense.id], [item.id for item in self.service.search(tag="meal")])

        updated = self.service.update_transaction(expense.id, {"amount": 20_000})
        self.assertEqual(20_000, updated.amount)
        self.service.budgets.set("2026-09", 500_000)
        summary = self.service.summary("2026-09", 3)
        self.assertEqual(3_000_000, summary["income"])
        self.assertEqual(20_000, summary["expense"])
        self.assertEqual(4.0, summary["usage"])

        self.service.delete_transaction(income.id)
        self.assertIsNone(self.service.transactions.get(income.id))

    def test_persistent_files_and_category_guard(self) -> None:
        item = self.service.add_transaction(
            date_value="2026-09-03", transaction_type="expense", category="transport", amount=2_000
        )
        data_dir = Path(self.temp.name)
        for filename in ("transactions.jsonl", "categories.jsonl", "budgets.jsonl"):
            self.assertTrue((data_dir / filename).exists())
        with self.assertRaises(BudgetError):
            self.service.remove_category(item.category)

    def test_csv_round_trip(self) -> None:
        self.service.add_transaction(
            date_value="2026-09-04", transaction_type="expense", category="food", amount=9_000
        )
        output = Path(self.temp.name) / "export.csv"
        self.assertEqual(1, self.service.export_csv(output, month="2026-09"))

        other = BudgetService(Path(self.temp.name) / "other")
        self.assertEqual((1, 0), other.import_csv(output))
        self.assertEqual(1, len(list(other.transactions.iter_all())))

    def test_validation(self) -> None:
        with self.assertRaises(BudgetError):
            self.service.add_transaction(
                date_value="2026-99-99", transaction_type="expense", category="food", amount=0
            )


if __name__ == "__main__":
    unittest.main()
