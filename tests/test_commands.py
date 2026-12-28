"""필수 기능 10가지."""
import csv

from tests.helpers import CliTestCase


class TestTransactions(CliTestCase):
    def test_first_run_creates_files_and_default_categories(self):
        self.assertIn("- food", self.ok("category", "list"))
        for name in ("transactions", "categories", "budgets"):
            self.assertTrue((self.data / f"{name}.jsonl").exists())

    def test_add_reasks_invalid_values_and_persists(self):
        code, out, err = self.run_cli("add", inputs=[
            "2024-13-40", "20240115", "2024-01-15", "spend", "expense",
            "none", "food", "0", "-5", "1.5", "15000", "점심", "meal, meal,friend",
        ])
        self.assertEqual(code, 0)
        self.assertIn("id=TX-000001", out)
        self.assertEqual(err.count("[오류]"), 7)
        self.assertIn("meal,friend", self.ok("list"))

    def test_interrupted_add_saves_nothing(self):
        self.fails("add", inputs=["2024-01-15"])
        self.assertIn("데이터 없음", self.ok("list"))

    def test_list_is_latest_first_and_limited(self):
        for date in ("2024-01-10", "2024-03-01", "2024-02-01", "2024-03-01"):
            self.add(date=date)
        self.assertEqual(
            self.ids(self.ok("list", "--limit", 3)), ["TX-000004", "TX-000002", "TX-000003"]
        )

    def test_search_conditions(self):
        self.add(date="2024-01-01", memo="Lunch box")
        self.add(date="2024-01-31", category="transport", tags="bus")
        self.add(date="2024-02-01", type="income", category="salary", tags="")
        for options, expected in (
            (("--from", "2024-01-31"), ["TX-000003", "TX-000002"]),
            (("--to", "2024-01-31"), ["TX-000002", "TX-000001"]),
            (("--category", "transport"), ["TX-000002"]),
            (("--type", "income"), ["TX-000003"]),
            (("--q", "lunch"), ["TX-000001"]),
            (("--tag", "bus"), ["TX-000002"]),
            (("--tag", "bu"), []),
            (("--type", "expense", "--from", "2024-01-02"), ["TX-000002"]),
        ):
            with self.subTest(options=options):
                self.assertEqual(self.ids(self.ok("search", *options)), expected)
        self.fails("search", "--from", "2024-02-01", "--to", "2024-01-01")

    def test_update(self):
        self.add()
        self.add(memo="그대로")
        self.ok("update", "--id", "TX-000001", "--amount", 9000, "--memo=", "--tags=")
        out = self.ok("list")
        self.assertIn("9,000", out)
        self.assertNotIn("점심", out)
        self.assertIn("그대로", out)
        self.fails("update", "--id", "TX-000001")
        self.fails("update", "--id", "TX-000001", "--amount", "-1")
        self.fails("update", "--id", "TX-000001", "--category", "none")
        self.assertIn("없는 데이터", self.fails("update", "--id", "TX-000099", "--memo", "x"))

    def test_deleted_id_is_not_reused(self):
        self.add()
        self.add()
        self.ok("delete", "--id", "TX-000002")
        self.assertIn("없는 데이터", self.fails("delete", "--id", "TX-000002"))
        self.assertEqual(self.add(), "TX-000003")


class TestSummaryAndBudget(CliTestCase):
    def test_summary_totals_top_and_warning(self):
        self.add(type="income", category="salary", amount="3000")
        self.add(category="food", amount="100")
        self.add(category="food", amount="150")
        self.add(category="rent", amount="200")
        self.add(category="etc", amount="50")
        self.add(date="2024-02-01", amount="999")
        self.ok("budget", "set", "--month", "2024-01", "--amount", 1000)
        out = self.ok("summary", "--month", "2024-01", "--top", 2)
        for text in ("수입: 3,000원", "지출: 500원", "잔액: 2,500원", "50.0%",
                     "1) food 250원", "2) rent 200원"):
            self.assertIn(text, out)
        self.assertNotIn("3)", out)
        self.assertNotIn("[경고]", out)

        self.ok("budget", "set", "--month", "2024-01", "--amount", 400)
        out = self.ok("summary", "--month", "2024-01")
        self.assertIn("125.0%", out)
        self.assertIn("[경고]", out)
        self.assertEqual(self.ok("budget", "list").strip(), "2024-01 예산 400원")

    def test_exact_budget_is_not_over(self):
        self.add(amount="400")
        self.ok("budget", "set", "--month", "2024-01", "--amount", 400)
        self.assertNotIn("[경고]", self.ok("summary", "--month", "2024-01"))

    def test_empty_month(self):
        self.assertIn("데이터 없음", self.ok("summary", "--month", "2030-01"))
        self.fails("summary", "--month", "2030-13")


class TestCategory(CliTestCase):
    def test_add_list_remove(self):
        self.ok("category", "add", inputs=["cafe"])
        self.assertIn("- cafe", self.ok("category", "list"))
        self.fails("category", "add", "--name", "cafe")
        self.ok("category", "remove", "--name", "cafe")
        self.assertNotIn("cafe", self.ok("category", "list"))
        self.fails("category", "remove", "--name", "cafe")

    def test_last_category_cannot_be_removed(self):
        for name in ("food", "transport", "rent", "salary"):
            self.ok("category", "remove", "--name", name)
        self.fails("category", "remove", "--name", "etc")
        self.assertEqual(self.ok("category", "list").strip(), "- etc")

    def test_used_category_needs_replacement(self):
        self.add()
        self.assertIn("사용 중", self.fails("category", "remove", "--name", "food"))
        for wrong in ("food", "none"):
            self.fails("category", "remove", "--name", "food", "--replace-with", wrong)
        self.ok("category", "remove", "--name", "food", "--replace-with", "etc")
        self.assertEqual(self.ids(self.ok("search", "--category", "etc")), ["TX-000001"])


class TestCsv(CliTestCase):
    def write_csv(self, text, encoding="utf-8"):
        path = self.root / "in.csv"
        path.write_text(text, encoding=encoding)
        return path

    def test_round_trip(self):
        self.add(memo='쉼표, "따옴표"', tags="a,b")
        self.add(date="2024-02-01")
        path = self.root / "out.csv"
        self.assertIn("(1 records)", self.ok("export", "--out", path, "--month", "2024-01"))
        with path.open(encoding="utf-8", newline="") as file:
            rows = list(csv.reader(file))
        self.assertEqual(rows, [
            ["date", "type", "category", "amount", "memo", "tags"],
            ["2024-01-15", "expense", "food", "15000", '쉼표, "따옴표"', "a,b"],
        ])
        self.assertIn("imported=1, skipped=0", self.ok("import", "--from", path))
        self.assertEqual(len(self.ids(self.ok("search", "--tag", "b"))), 2)
        self.assertEqual(self.add(), "TX-000004")

    def test_export_needs_period_and_safe_path(self):
        path = self.root / "out.csv"
        self.fails("export", "--out", path)
        self.ok("export", "--out", path, "--from", "2024-01-01", "--to", "2024-01-31")
        self.fails("export", "--out", self.root / "none" / "a.csv", "--month", "2024-01")
        self.add()
        target = self.data / "transactions.jsonl"
        self.fails("export", "--out", target, "--month", "2024-01")
        self.assertEqual(len(self.ids(self.ok("list"))), 1)

    def test_import_skips_invalid_rows_with_reason(self):
        path = self.write_csv(
            "date,type,category,amount\n"
            "2024-01-01,expense,food,100\n"
            "2024-02-30,expense,food,100\n"
            "2024-01-01,expense,none,100\n"
            "2024-01-01,expense,food,-1\n"
            "2024-01-01,expense\n",
            encoding="utf-8-sig",
        )
        code, out, err = self.run_cli("import", "--from", path)
        self.assertEqual(code, 0)
        self.assertIn("imported=1, skipped=4", out)
        self.assertIn("3번째 줄", err)

    def test_import_broken_quotes_reports_line_and_saves_nothing(self):
        path = self.write_csv(
            'date,type,category,amount,memo\n'
            '2024-01-01,expense,food,1,a\n2024-01-02,expense,food,2,"a"b\n'
        )
        self.assertIn("번째 줄", self.fails("import", "--from", path))
        self.assertIn("데이터 없음", self.ok("list"))

    def test_import_file_errors_save_nothing(self):
        self.fails("import", "--from", self.root / "none.csv")
        self.fails("import", "--from", self.write_csv("date,type\n"))
        self.fails("import", "--from", self.write_csv(
            "date,type,category,amount,memo\n2024-01-01,expense,food,1,점심\n", "cp949"))
        self.assertIn("데이터 없음", self.ok("list"))
