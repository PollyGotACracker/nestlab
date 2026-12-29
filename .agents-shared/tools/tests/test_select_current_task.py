"""기존 작업을 현재 진행 작업으로 지정하는 작업 색인 갱신을 검증한다."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from create_task_docs import create

TASK = "20261106-130000-example"


class SelectCurrentTask(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    # 색인의 현재 진행 작업만 지정 작업으로 바꾸고 작업 단계는 유지하며, 없는 작업은 종료 코드 2이다.
    def test_select_current_task(self):
        script = Path(__file__).resolve().parents[1] / "select_current_task.py"
        other = "20261106-140000-other"
        create(self.root, TASK, "첫 작업", "plan")
        create(self.root, other, "둘째 작업", "plan")
        index = self.root / ".agent-logs/task/index.md"
        self.assertIn(f"- [둘째 작업]({other}/status.md), 계획", index.read_text(encoding="utf-8").split("## 미완료 작업")[0])
        status = self.root / ".agent-logs/task/{}/status.md".format(TASK)
        before = status.read_bytes()
        run = lambda *args: subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), *args, "--root", str(self.root)],
                                           capture_output=True, text=True, encoding="utf-8")
        result = run("--task", TASK)
        self.assertEqual(result.returncode, 0, result.stderr)
        current = index.read_text(encoding="utf-8").split("## 미완료 작업")[0]
        self.assertIn(f"- [첫 작업]({TASK}/status.md), 계획", current)
        self.assertNotIn(other, current)
        self.assertEqual(status.read_bytes(), before)
        missing = run("--task", "20261106-150000-missing")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("경과 문서가 없는 작업", missing.stderr)


if __name__ == "__main__":
    unittest.main()
