"""Run from the repository root with python -m benchmarks.profile_100k."""
import cProfile
from contextlib import closing
from datetime import date, timedelta
import hashlib
import json
import platform
import pstats
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Iterable

from budget_app.models import Transaction
from budget_app.services import BudgetService


COUNT = 100_000


def ids_digest(ids: Iterable[str]) -> tuple[int, str]:
    digest = hashlib.sha256()
    count = 0
    for tx_id in ids:
        digest.update((tx_id + "\n").encode())
        count += 1
    return count, digest.hexdigest()


def measure(label, operation):
    start = perf_counter()
    result = operation()
    print(f"{label}: {perf_counter() - start:.3f}s", flush=True)
    return result


def main() -> None:
    print(platform.platform(), platform.machine(), platform.python_version(), flush=True)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        service = BudgetService(root)
        path = service.transactions.path
        days = [(date(2024, 1, 1) + timedelta(days=n)).isoformat() for n in range(366)]

        def day(n: int) -> str:
            return days[(n * 17) % len(days)]

        with path.open("w", encoding="utf-8") as stream:
            for n in range(1, COUNT + 1):
                txn = Transaction(f"TX-{n:06d}", "expense", day(n), n, "food",
                                  tags=("sample",) if n % 100 == 0 else ())
                stream.write(json.dumps(txn.to_dict()) + "\n")
        order = sorted(range(1, COUNT + 1), key=lambda n: (day(n), n), reverse=True)

        def check(label, records, expected):
            actual = measure(label, lambda: ids_digest(item.id for item in records))
            reference = ids_digest(f"TX-{n:06d}" for n in expected)
            if actual != reference:
                raise AssertionError(f"{label}: count or order differs")
            print(f"  {actual[0]:,} verified", flush=True)

        check("list 20", service.search(limit=20), order[:20])
        sample = [n for n in order if n % 100 == 0]
        check("search tag", service.search(tag="sample"), sample)
        profiler = cProfile.Profile()
        profiler.runcall(ids_digest, (item.id for item in service.search(tag="sample")))
        pstats.Stats(profiler).strip_dirs().sort_stats("cumulative").print_stats(
            r"json.*loads|:.*\(loads\)|from_dict|matching|nlargest|iter_all"
        )
        check("search all", service.search(), order)

        # Experimental, rebuildable index. JSONL remains the source of each returned row.
        with closing(sqlite3.connect(root / "experiment.db")) as db:
            def offsets():
                with path.open("rb") as stream:
                    while True:
                        offset = stream.tell()
                        line = stream.readline()
                        if not line:
                            return
                        row = json.loads(line)
                        yield row["date"], int(row["id"][3:]), offset

            def build_index():
                db.execute("CREATE TABLE offsets(day TEXT, id INTEGER, pos INTEGER)")
                db.executemany("INSERT INTO offsets VALUES (?, ?, ?)", offsets())
                db.execute("CREATE INDEX newest ON offsets(day DESC, id DESC)")
                db.commit()

            measure("build index", build_index)
            print(f"  temporary index database: {(root / 'experiment.db').stat().st_size:,} bytes")

            def indexed():
                with path.open("rb") as stream:
                    for (offset,) in db.execute("SELECT pos FROM offsets ORDER BY day DESC, id DESC"):
                        stream.seek(offset)
                        yield Transaction.from_dict(json.loads(stream.readline()))

            check("indexed search all", indexed(), order)


if __name__ == "__main__":
    main()
