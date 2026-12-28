"""테스트마다 임시 저장 폴더를 만들고 실제 명령을 실행한다."""
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from budget_app.cli import main


class CliTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"

    def run_cli(self, *args, inputs=()):
        """(종료 코드, 표준 출력, 오류 출력)을 돌려준다. 입력이 모자라면 EOF가 된다."""
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("builtins.input", side_effect=[*inputs, EOFError]),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = main(["--data-dir", str(self.data), *map(str, args)])
        self.assertNotIn("Traceback", err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args, inputs=()):
        code, out, err = self.run_cli(*args, inputs=inputs)
        self.assertEqual(code, 0, err)
        return out

    def fails(self, *args, inputs=()):
        code, _, err = self.run_cli(*args, inputs=inputs)
        self.assertNotEqual(code, 0)
        self.assertIn("[오류]", err)
        self.assertIn("[힌트]", err)
        return err

    def add(self, date="2024-01-15", type="expense", category="food",
            amount="15000", memo="점심", tags="meal"):
        out = self.ok("add", inputs=[date, type, category, amount, memo, tags])
        return out.strip().rsplit("id=", 1)[1]

    def ids(self, output):
        return [line[:9] for line in output.splitlines() if line.startswith("TX-")]
