"""기존 작업을 현재 진행 작업으로 지정하는 작업 색인 갱신을 검증한다."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_document_generator.index import create
from sub_task_index import refresh_index, selected_status

TASK = "20261106-130000-example"


class SelectCurrentTask(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    # 색인의 현재 진행 작업만 지정 작업으로 바꾸고 경과 문서는 유지하며, 없는 작업은 종료 코드 2이다.
    def test_select_current_task(self):
        script = Path(__file__).resolve().parents[1] / "task_selector/index.py"
        other = "20261106-140000-other"
        create(self.root, TASK, "첫 작업")
        create(self.root, other, "둘째 작업")
        index = self.root / ".agent-logs/task/index.md"
        self.assertIn(f"- [둘째 작업]({other}/status.md), 진행 중", index.read_text(encoding="utf-8").split("## 미완료 작업")[0])
        status = self.root / ".agent-logs/task/{}/status.md".format(TASK)
        before = status.read_bytes()
        run = lambda *args: subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), *args, "--root", str(self.root)],
                                           capture_output=True, text=True, encoding="utf-8")
        result = run("-t", TASK)
        self.assertEqual(result.returncode, 0, result.stderr)
        current = index.read_text(encoding="utf-8").split("## 미완료 작업")[0]
        self.assertIn(f"- [첫 작업]({TASK}/status.md), 진행 중", current)
        self.assertNotIn(other, current)
        self.assertEqual(status.read_bytes(), before)
        selected = index.read_bytes()
        self.assertEqual(run("-t", TASK).returncode, 0)
        self.assertEqual(index.read_bytes(), selected)
        status.write_text("# 첫 작업\n- 작업 단계: 완료\n", encoding="utf-8")
        done = run("-t", TASK)
        self.assertEqual(done.returncode, 2)
        self.assertIn("이미 완료한 작업", done.stderr)
        missing = run("--task", "20261106-150000-missing")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("경과 문서가 없는 작업", missing.stderr)

    # 이전 색인의 계획 및 구현 항목을 읽고, 경과 문서를 수정하지 않고 색인만 갱신한다.
    def test_legacy_index(self):
        status, = create(self.root, TASK, "기존 작업")
        index = status.parent.parent / "index.md"
        for stage in ("계획", "구현"):
            with self.subTest(stage=stage):
                status.write_text(f"# 기존 작업\n- 작업 단계: {stage}\n", encoding="utf-8")
                before = status.read_bytes()
                index.write_text(index.read_text(encoding="utf-8").replace(", 진행 중", f", {stage}"), encoding="utf-8")
                self.assertTrue(selected_status(self.root).samefile(status))
                refresh_index(self.root, TASK)
                self.assertIn(f"({TASK}/status.md), 진행 중", index.read_text(encoding="utf-8"))
                self.assertEqual(status.read_bytes(), before)
        status.write_text("# 기존 작업\n- 완료 시각: 2026.12.30 15:00:00\n", encoding="utf-8")
        refresh_index(self.root, TASK)
        self.assertIsNone(selected_status(self.root))
        self.assertIn(TASK, index.read_text(encoding="utf-8").split("## 완료 작업 목록")[1])


if __name__ == "__main__":
    unittest.main()
