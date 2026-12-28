"""저장 안정성, 스트리밍, 보너스 기능, 종료 코드."""
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

from budget_app import storage
from budget_app.formatter import display_width
from budget_app.models import Transaction
from budget_app.storage import TransactionRepository
from tests.helpers import CliTestCase


class TestStorage(CliTestCase):
    def test_failed_replace_keeps_original(self):
        self.add()
        path = self.data / "transactions.jsonl"
        before = path.read_bytes()
        with patch("budget_app.storage.os.replace", side_effect=PermissionError("잠김")):
            self.fails("update", "--id", "TX-000001", "--amount", 1)
            self.fails("delete", "--id", "TX-000001")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.data.glob("*.tmp")), [])

    def test_corrupted_line_is_reported_not_lost(self):
        self.add()
        path = self.data / "transactions.jsonl"
        with path.open("a", encoding="utf-8") as file:
            file.write("{broken\n")
        before = path.read_bytes()
        self.assertIn("2번째 줄", self.fails("list"))
        self.fails("delete", "--id", "TX-000001")
        self.assertEqual(path.read_bytes(), before)

    def test_append_after_missing_newline(self):
        self.add()
        path = self.data / "transactions.jsonl"
        path.write_bytes(path.read_bytes().rstrip(b"\n"))
        self.add()
        self.assertEqual(len(self.ids(self.ok("list"))), 2)

    def test_stream_is_lazy(self):
        self.add()
        path = self.data / "transactions.jsonl"
        with path.open("a", encoding="utf-8") as file:
            file.write("{broken\n")
        stream = TransactionRepository(path).stream()
        # 둘째 줄이 손상됐어도 첫 줄은 읽힌다. 미리 전부 읽지 않는다는 뜻이다.
        self.assertEqual(next(stream).id, "TX-000001")
        stream.close()

    def test_external_sort_matches_normal_sort(self):
        path = self.root / "many.jsonl"
        repository = TransactionRepository(path)
        items = [
            Transaction(f"TX-{n:06d}", "expense", f"2024-01-{n * 7 % 28 + 1:02d}",
                        n, "food", "", [])
            for n in range(1, 101)
        ]
        repository.rewrite(items)
        expected = sorted(items, key=lambda tx: tx.sort_key, reverse=True)
        for size in (7, 50, 100, 1000):
            with self.subTest(size=size), patch.object(storage, "SORT_CHUNK_SIZE", size):
                self.assertEqual(list(repository.latest(lambda tx: True)), expected)


class TestBonus(CliTestCase):
    def test_backup_contains_all_files(self):
        self.add()
        first = Path(self.ok("backup").strip().split("] ")[1])
        second = Path(self.ok("backup").strip().split("] ")[1])
        self.assertNotEqual(first, second)
        with zipfile.ZipFile(first) as archive:
            self.assertEqual(
                archive.read("transactions.jsonl"),
                (self.data / "transactions.jsonl").read_bytes(),
            )
            self.assertEqual(len(archive.namelist()), 5)

    def test_recurring_is_created_once_per_month(self):
        self.ok("recurring", "add", inputs=["31", "expense", "rent", "500000", "월세", "home"])
        self.assertIn("RC-000001", self.ok("recurring", "list"))
        self.assertIn("created=1", self.ok("recurring", "apply", "--month", "2024-02"))
        self.assertIn("2024-02-29", self.ok("list"))
        self.assertIn("created=0, skipped=1",
                      self.ok("recurring", "apply", "--month", "2024-02"))
        self.ok("recurring", "apply", "--month", "2024-03")
        self.assertEqual(len(self.ids(self.ok("list"))), 2)

    def test_recurring_follows_category_replacement_and_removal(self):
        self.ok("recurring", "add", inputs=["1", "expense", "rent", "1", "", ""])
        self.fails("category", "remove", "--name", "rent")
        self.ok("category", "remove", "--name", "rent", "--replace-with", "etc")
        self.assertIn("etc", self.ok("recurring", "list"))
        self.ok("recurring", "remove", "--id", "RC-000001")
        self.fails("recurring", "remove", "--id", "RC-000001")

    def test_table_columns_are_aligned(self):
        self.add(memo="한글 메모")
        self.add(memo="ascii")
        self.ok("category", "add", "--name", "가" * 20)
        self.add(memo="긴 메모 " * 20, category="가" * 20, amount="9" * 15)
        lines = self.ok("list").splitlines()
        positions = {display_width(line[: line.rindex("|")]) for line in (lines[0], *lines[2:])}
        self.assertEqual(len(positions), 1)


class TestCommandLine(CliTestCase):
    def test_help_for_every_command(self):
        for command in ("", "add", "list", "search", "summary", "update", "delete", "budget",
                        "budget set", "budget list", "category", "category add",
                        "category list", "category remove", "import", "export", "backup",
                        "recurring", "recurring add", "recurring list", "recurring remove",
                        "recurring apply"):
            with self.subTest(command=command):
                self.assertIn("usage:", self.ok(*command.split(), "--help"))

    def test_usage_errors(self):
        for args in ((), ("none",), ("list", "--limit", "0"), ("list", "--lim", "1"),
                     ("summary",), ("delete",)):
            with self.subTest(args=args):
                self.fails(*args)

    def test_verbose_log_and_option_after_command(self):
        self.add()
        _, _, err = self.run_cli("summary", "--month", "2024-01", "--verbose")
        self.assertRegex(err, r"\[로그\] summarize 완료 \([0-9.]+ms\)")

    def test_every_command_logs_time(self):
        for command in (["list"], ["search"], ["category", "list"]):
            with self.subTest(command=command):
                _, _, err = self.run_cli(*command, "--verbose")
                self.assertRegex(err, r"\[로그\] run_\w+ 완료")

    def test_closed_pipe_is_quiet(self):
        self.add()
        process = subprocess.Popen(
            [sys.executable, "-m", "budget_app", "--data-dir", str(self.data), "list"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=Path(__file__).resolve().parent.parent,
        )
        process.stdout.close()
        errors = process.stderr.read()
        process.stderr.close()
        self.assertEqual(process.wait(timeout=30), 0)
        self.assertEqual(errors, b"")

    def test_real_process_exit_codes(self):
        base = [sys.executable, "-X", "utf8", "-m", "budget_app", "--data-dir", str(self.data)]
        root = Path(__file__).resolve().parent.parent
        for args, inputs, expected in (
            (["list"], "", 0),
            (["add"], "2024-01-01\nexpense\nfood\n100\n\n\n", 0),
            (["delete", "--id", "TX-000099"], "", 1),
            (["none"], "", 2),
        ):
            with self.subTest(args=args):
                result = subprocess.run(
                    [*base, *args], input=inputs, capture_output=True,
                    encoding="utf-8", cwd=root, timeout=30,
                )
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
