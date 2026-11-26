"""Acceptance tests for the assignment, through the public module entry point."""
import csv
from dataclasses import fields, is_dataclass
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from budget_app.cli import run
from budget_app.models import Transaction
from budget_app.services import BudgetService


ROOT = Path(__file__).resolve().parents[1]


class BudgetCliTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data"

    def invoke(self, *args, stdin=""):
        return subprocess.run(
            [sys.executable, "-m", "budget_app", *map(str, args)],
            input=stdin, text=True, capture_output=True, cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=15,
        )

    def cli(self, *args, stdin="", error=False):
        result = self.invoke(*args, stdin=stdin)
        if error:
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn("[오류]", result.stderr)
            self.assertIn("[힌트]", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def add(self, day="2024-01-15", kind="expense", category="food",
            amount="15", memo="", tags="", error=False):
        return self.cli("add", stdin="\n".join([day, kind, category, amount, memo, tags, ""]),
                        error=error)

    def records(self):
        return [json.loads(line) for line in (self.data / "transactions.jsonl").read_text().splitlines()]

    def test_readme_documents_submission_requirements(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for name in ["transactions", "categories", "budgets"]:
            self.assertIn(f"data/{name}.jsonl", readme)
        for command in ["add", "list", "search", "summary", "budget", "category", "update",
                        "delete", "export", "import"]:
            self.assertIn(f" {command}", readme)
        for field in BudgetService.CSV_FIELDS:
            self.assertIn(f"| `{field}` |", readme)
        self.assertIn("UTF-8", readme)
        self.assertIn("python3 -m budget_app", readme)

    def test_command_logging_and_timing(self):
        self.add(memo="private memo")
        normal = self.invoke("list")
        verbose = self.invoke("--verbose", "list")
        self.assertEqual(normal.stderr, "")
        self.assertEqual(normal.stdout, verbose.stdout)
        self.assertIn("private memo", verbose.stdout)
        self.assertNotIn("private memo", verbose.stderr)
        self.assertEqual(verbose.returncode, 0)
        self.assertIn("command=list start", verbose.stderr)
        self.assertRegex(verbose.stderr, r"run elapsed_ms=\d+\.\d{2}")
        self.assertIn("command=list exit=0", verbose.stderr)
        failed = self.cli("--verbose", "list", "--limit", "0", error=True)
        self.assertIn("command=list exit=2", failed)
        self.assertIn("elapsed_ms=", failed)

    def test_help_for_every_command_and_subcommand(self):
        commands = ["", "add", "list", "search", "summary", "budget", "budget set",
                    "budget show", "category", "category add", "category list",
                    "category remove", "update", "delete", "export", "import"]
        for command in commands:
            with self.subTest(command=command):
                self.assertIn("usage:", self.cli(*command.split(), "--help"))
        self.cli("list", "--limit", "x", error=True)
        self.cli("delete", error=True)
        self.assertTrue(hasattr(run, "__wrapped__"))

    def test_first_run_storage_and_model(self):
        other = self.root / "custom"
        self.assertIn("food", self.cli("--data-dir", other, "category", "list"))
        self.assertFalse(self.data.exists())
        self.assertEqual({p.name for p in other.iterdir()},
                         {"transactions.jsonl", "categories.jsonl", "budgets.jsonl"})
        (other / "categories.jsonl").write_text("")
        self.assertIn("food", self.cli("--data-dir", other, "category", "list"))
        self.assertTrue(is_dataclass(Transaction))
        self.assertEqual({f.name for f in fields(Transaction)},
                         {"id", "type", "date", "amount", "category", "memo", "tags"})
        self.assertIn("[저장 완료] id=TX-000001", self.add(memo="점심", tags="meal, work"))
        self.assertIn("TX-000002", self.add(kind="income", category="salary"))
        first, second = self.records()
        self.assertEqual(first, dict(id="TX-000001", type="expense", date="2024-01-15",
                                     amount=15, category="food", memo="점심", tags=["meal", "work"]))
        self.assertEqual((second["memo"], second["tags"]), ("", []))

    def test_invalid_add_does_not_persist(self):
        for field in [dict(day="20240115"), dict(day="2023-02-29"), dict(kind="transfer"),
                      dict(amount="-1"), dict(amount="0"), dict(amount="1.5"), dict(category="absent")]:
            with self.subTest(field=field):
                message = self.add(**field, error=True)
                if "category" in field:
                    self.assertIn("category add", message)
        self.assertIn("날짜 형식", self.cli("add", stdin="2024-13-40\n", error=True))
        self.cli("add", stdin="2024-01-01\n", error=True)
        self.assertEqual(self.records(), [])

    def test_list_search_order_limits_and_filters(self):
        self.add(day="2024-01-31", memo="Coffee", tags="meal")
        self.add(day="2024-01-01", memo="Tea", tags="meal")
        self.add(day="2024-01-31", kind="income", category="salary", memo="coffee", tags="work")
        def ids(*args):
            return [line.split(" | ")[0] for line in self.cli(*args).splitlines()]
        first, second, third = [f"TX-{n:06d}" for n in (1, 2, 3)]
        self.assertEqual(ids("list", "--limit", "2"), [third, first])
        self.assertEqual(ids("search"), [third, first, second])
        for options, expected in [
            (["--from", "2024-01-31"], [third, first]), (["--to", "2024-01-01"], [second]),
            (["--category", "food"], [first, second]), (["--type", "income"], [third]),
            (["--q", "COFF"], [third, first]), (["--tag", "meal"], [first, second]),
            (["--from", "2024-01-31", "--to", "2024-01-31", "--category", "food",
              "--type", "expense", "--q", "fee", "--tag", "meal"], [first]),
        ]:
            with self.subTest(options=options):
                self.assertEqual(ids("search", *options), expected)
        self.cli("list", "--limit", "0", error=True)

    def test_streaming_across_pages_and_default_limit(self):
        service = BudgetService(self.data)
        count = 531
        for n in range(1, count + 1):
            day = f"2024-01-{1 + n % 28:02d}"
            service.transactions.add(Transaction(f"TX-{n:06d}", "expense", day, n, "food"))
        self.assertTrue(inspect.isgenerator(service.search()))
        expected = sorted(range(1, count + 1), key=lambda n: (n % 28, n), reverse=True)
        for cmd, ids in [(("list",), expected[:20]), (("list", "--limit", "300"), expected[:300]),
                         (("search",), expected)]:
            output = self.cli(*cmd)
            self.assertEqual([line.split(" | ")[0] for line in output.splitlines()],
                             [f"TX-{n:06d}" for n in ids])

    def test_update_delete_and_category_guard(self):
        self.assertIn("[저장 완료]", self.cli("category", "add", stdin="books\n"))
        self.assertIn("books", self.cli("category", "list"))
        self.add(category="books", tags="a,b")
        self.cli("category", "remove", "--name", "books", error=True)
        self.assertIn("books", self.cli("category", "list"))
        self.assertIn("[수정 완료]", self.cli("update", "--id", "TX-000001", "--amount", "25"))
        self.assertEqual(self.records()[0]["tags"], ["a", "b"])
        self.cli("update", "--id", "TX-000001", "--date", "2024-02-29", "--type", "income",
                 "--category", "salary", "--memo", "새 메모", "--tags", "x,y")
        expected = dict(id="TX-000001", date="2024-02-29", type="income", category="salary",
                        amount=25, memo="새 메모", tags=["x", "y"])
        self.assertEqual(self.records(), [expected])
        self.cli("update", "--id", "TX-000001", "--amount", "-1", error=True)
        self.assertEqual(self.records(), [expected])
        self.assertIn("[삭제 완료]", self.cli("category", "remove", "--name", "books"))
        self.assertNotIn("books", self.cli("category", "list"))
        self.assertIn("[삭제 완료]", self.cli("delete", "--id", "TX-000001"))
        for cmd in ("update", "delete"):
            self.assertIn("찾을 수 없습니다", self.cli(cmd, "--id", "TX-000001", error=True))
        self.assertEqual(self.records(), [])

    def test_monthly_summary_and_persistent_budget(self):
        self.add(kind="income", category="salary", amount="1000")
        self.add(amount="160")
        self.add(amount="60")
        self.add(category="transport", amount="200")
        self.add(day="2024-02-01", amount="800")
        for budget, rate, warning in [(840, "50.0%", False), (420, "100.0%", False),
                                      (210, "200.0%", True)]:
            self.assertIn("[저장 완료]", self.cli("budget", "set", "--month", "2024-01", "--amount", budget))
            self.assertIn(str(budget), self.cli("budget", "show", "--month", "2024-01"))
            output = self.cli("summary", "--month", "2024-01", "--top", "1")
            for part in ["총 수입: 1,000원", "총 지출: 420원", "잔액: 580원", "1) food 220원", rate]:
                self.assertIn(part, output)
            self.assertNotIn("transport", output)
            self.assertEqual("WARNING" in output, warning)
        self.assertIn("2) transport 200원", self.cli("summary", "--month", "2024-01"))
        self.cli("budget", "set", "--month", "2024-03", "--amount", "100")
        empty = self.cli("summary", "--month", "2024-03")
        self.assertIn("데이터 없음", empty)
        self.assertIn("0.0%", empty)
        self.assertIn("2024-03", self.cli("budget", "show"))
        self.cli("budget", "set", "--month", "2024-1", "--amount", "42", error=True)

    def test_missing_ids_leave_transaction_file_untouched(self):
        self.add()
        path = self.data / "transactions.jsonl"
        before = path.stat()
        for command in ("update", "delete"):
            self.cli(command, "--id", "TX-999999", error=True)
            after = path.stat()
            self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

    def test_csv_skips_report_physical_lines_and_reasons(self):
        source = self.root / "mixed.csv"
        source.write_text('date,type,category,amount,memo\n'
                          '2024-01-01,expense,food,20,"두 줄\n메모"\n'
                          '\n2024-01-02,expense,food,0,\n'
                          '2024-01-03,expense,food,10,,extra\n'
                          '2024-01-04,expense,food,30,\n', encoding="utf-8")
        result = self.invoke("import", "--from", source)
        self.assertEqual(result.returncode, 0)
        self.assertIn("imported=2, skipped=2", result.stdout)
        self.assertIn("CSV 5행: 금액은 0보다 커야 합니다.", result.stderr)
        self.assertIn("CSV 6행: 헤더보다 열이 많습니다.", result.stderr)
        self.assertEqual([row["amount"] for row in self.records()], [20, 30])

    def test_csv_schema_optional_fields_and_round_trip(self):
        source = self.root / "source.csv"
        source.write_text('date,type,category,amount,memo,tags\n'
                          '2024-02-29,expense,food,40,"점심, 커피","meal,work"\n'
                          '2024-02-01,income,salary,200\n2024-03-01,expense,food,10\n'
                          '2024-02-30,expense,food,20\n2024-02-01,expense\n', encoding="utf-8-sig")
        self.assertIn("imported=3, skipped=2", self.cli("import", "--from", source))
        target = self.root / "exports" / "feb.csv"
        self.assertIn("2 records", self.cli("export", "--out", target, "--month", "2024-02"))
        with target.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(reader.fieldnames, ["date", "type", "category", "amount", "memo", "tags"])
            rows = list(reader)
        self.assertEqual([r["date"] for r in rows], ["2024-02-29", "2024-02-01"])
        self.assertEqual((rows[0]["memo"], rows[0]["tags"]), ("점심, 커피", "meal,work"))
        other = self.root / "other"
        self.assertIn("imported=2, skipped=0", self.cli("--data-dir", other, "import", "--from", target))
        self.assertIn("점심, 커피", self.cli("--data-dir", other, "search", "--tag", "work"))
        self.assertIn("1 records", self.cli("export", "--out", target, "--from", "2024-03-01",
                                           "--to", "2024-03-01"))
        source.write_text("date,type,category,amount\n2024-02-15,expense,food,99\n")
        self.assertIn("imported=1, skipped=0", self.cli("import", "--from", source))

    def test_failed_file_operations_preserve_data(self):
        self.add()
        tx = self.data / "transactions.jsonl"
        before = tx.read_bytes()
        out = self.root / "out.csv"
        out.write_bytes(b"previous export")
        for options in [[], ["--from", "2024-01-01"], ["--to", "2024-01-01"],
                        ["--from", "bad", "--to", "2024-01-01"],
                        ["--from", "2024-02-01", "--to", "2024-01-01"]]:
            self.cli("export", "--out", out, *options, error=True)
            self.assertEqual(out.read_bytes(), b"previous export")
        self.cli("export", "--out", tx, "--month", "2024-01", error=True)
        for contents in ["type,category,amount\n", 'date,type,category,amount\n'
                         '2024-01-01,expense,food,20\n"unclosed']:
            source = self.root / "broken.csv"
            source.write_text(contents)
            self.cli("import", "--from", source, error=True)
            self.assertEqual(tx.read_bytes(), before)
        service = BudgetService(self.data)
        with patch("budget_app.storage.os.replace", side_effect=OSError("write failure")):
            for action in [lambda: service.update_transaction("TX-000001", {"amount": 4}),
                           lambda: service.delete_transaction("TX-000001")]:
                with self.assertRaises(OSError):
                    action()
                self.assertEqual(tx.read_bytes(), before)
        with tx.open("ab") as stream:
            stream.write(b"broken json\n")
        self.cli("export", "--out", out, "--month", "2024-01", error=True)
        self.assertEqual(out.read_bytes(), b"previous export")
