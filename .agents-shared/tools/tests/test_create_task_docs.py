"""단계별 문서 생성과 경로 및 기존 파일 보존을 검증한다."""
import sys
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from create_task_docs import create
import sub_docs
import sub_spec

TASK = "20261106-130000-example"


class CreateTaskDocs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    # 문서 종류와 파일 이름은 스킬 설치 없이 같은 독립 템플릿 원본을 읽는다.
    def test_document_templates_match_independent_sources(self):
        templates = Path(__file__).resolve().parents[2] / "templates" / "workflow"
        with patch.object(sub_docs, "SKILLS", self.root / "missing-skills"):
            for kind, name in {"state": "status", "input": "spec", "research": "research", "refute": "refute"}.items():
                with self.subTest(kind=kind, name=name):
                    expected = (templates / f"log-{name}.md").read_text(encoding="utf-8").rstrip("\n")
                    self.assertEqual(sub_docs.template_text(kind), expected)
                    self.assertEqual(sub_docs.template_text(name), expected)

    def test_stages_and_existing_bytes_without_skills(self):
        with patch.object(sub_docs, "SKILLS", self.root / "missing-skills"):
            # 계획 단계는 경과, 조사, 반증, 구현 문서를 한 번에 생성하고 색인의 현재 진행 작업으로 선택한다.
            paths = create(self.root, TASK, "한글 제목", "plan")
            self.assertEqual([p.name for p in paths], ["status.md", "research.md", "refute.md", "spec.md"])
            status, research, refute, spec = paths
            text = status.read_text(encoding="utf-8")
            self.assertIn("# 한글 제목\n", text)
            self.assertRegex(text, rf"- 작업 ID: {TASK}\n- 생성 시각: \d{{4}}\.\d\d\.\d\d \d\d:\d\d:\d\d\n- 완료 시각: 없음\n- 작업 단계: 계획")
            self.assertNotIn("- 작업 상태:", text)
            self.assertIn("# 조사 문서\n", research.read_text(encoding="utf-8"))
            self.assertIn("# 반증 문서", refute.read_text(encoding="utf-8"))
            self.assertIn("# 구현 문서", spec.read_text(encoding="utf-8"))
            self.assertEqual(sub_docs.missing_titles(spec.read_text(encoding="utf-8"), "spec"), [])
            fields = {"요구사항": "요구사항 3. 요청", "목표": "확정 목표.", "문제": "문제",
                      "대상": "파일", "범위": "수정", "경계": "없음", "구현 내용": "구현한다.",
                      "기대 결과": "확정 결과.", "한계": "없음 (출처: https://example.com/a)", "잠재 위험": "없음",
                      "사후 실측": "Stop hook 실측", "사후 실측 사유": "모델 응답 확인"}
            body = sub_spec.apply(sub_docs.section(spec.read_text(encoding="utf-8"), "구현안 목록"),
                                  [("confirm", 1, "요구", fields, "2026-11-16 10:00:00")], {1: "요구"})
            self.assertTrue(sub_spec.cells(body)[1].startswith("2026-11-16 10:00:00\n--\n- 확정 결과.\n--\n"))
            self.assertIn("### 구현안 1. 요구\n", body)
            for cell in ("#### 목표\n\n- 확정 목표.\n", "#### 기대 결과\n\n- 확정 결과.\n", "#### 한계\n\n- 없음 (출처: https://example.com/a)\n",
                         "#### 사후 실측\n\n- Stop hook 실측\n", "#### 사후 실측 사유\n\n- 모델 응답 확인\n"):
                self.assertIn(cell, body)
            self.assertNotIn("## 문제 정의", text)
            index = (self.root / ".agent-logs/task/index.md").read_text(encoding="utf-8")
            self.assertIn(f"## 현재 진행 작업\n\n<!-- <작업 링크>, <작업 단계> -->\n\n- [한글 제목]({TASK}/status.md), 계획", index)

            # 다시 생성하면 기존 문서의 바이트를 보존하고, plan 밖 단계 이름은 거부한다.
            status.write_bytes(b"existing\r\nbytes")
            self.assertEqual(create(self.root, TASK, "변경 제목", "plan"), [])
            self.assertEqual(status.read_bytes(), b"existing\r\nbytes")
            for stage in ("research", "refute", "review", "implement"):
                with self.subTest(stage=stage), self.assertRaises(ValueError):
                    create(self.root, TASK, "제목", stage)

    def test_invalid_id_and_title(self):
        for task in ("", "../escape", TASK + "/../escape", "20261106-130000-../escape"):
            with self.subTest(task=task), self.assertRaises(ValueError):
                create(self.root, task, "제목", "plan")
        for title in ("", "제목\n## 절"):
            with self.assertRaises(ValueError):
                create(self.root, TASK, title, "review")
        self.assertFalse((self.root / ".agent-logs").exists())

    def test_external_project_cli(self):
        script = Path(__file__).resolve().parents[1] / "create_task_docs.py"
        command = [sys.executable, "-B", "-X", "utf8", str(script), "--task", TASK,
                   "--title", "외부 프로젝트", "--stage", "plan", "--root", str(self.root)]
        subprocess.run(command, cwd=self.root, check=True, capture_output=True, text=True, encoding="utf-8")
        status = self.root / ".agent-logs" / "task" / TASK / "status.md"
        self.assertIn("# 외부 프로젝트", status.read_text(encoding="utf-8"))
        status.write_bytes(b"existing bytes\r\n")
        subprocess.run(command, cwd=self.root, check=True, capture_output=True)
        self.assertEqual(status.read_bytes(), b"existing bytes\r\n")
        self.assertFalse((self.root / ".agents-shared").exists())

    def test_external_directory_link(self):
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside)
            preserved = external / "preserved.txt"
            preserved.write_bytes(b"external bytes\r\n")
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / ".agent-logs"), str(external)],
                               check=True, capture_output=True)
            else:
                (self.root / ".agent-logs").symlink_to(external, target_is_directory=True)
            try:
                with self.assertRaises(ValueError):
                    create(self.root, TASK, "제목", "plan")
                self.assertEqual(list(external.iterdir()), [preserved])
                self.assertEqual(preserved.read_bytes(), b"external bytes\r\n")
            finally:
                if os.name == "nt":
                    os.rmdir(self.root / ".agent-logs")
                else:
                    (self.root / ".agent-logs").unlink()

    def test_external_file_symlink(self):
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside)
            preserved = external / "status.md"
            preserved.write_bytes(b"external file\r\n")
            folder = self.root / ".agent-logs" / "task" / TASK
            folder.mkdir(parents=True)
            try:
                (folder / "status.md").symlink_to(preserved)
            except OSError as error:
                self.skipTest(f"파일 symlink 생성 권한 없음: {error}")
            with self.assertRaises(ValueError):
                create(self.root, TASK, "제목", "plan")
            self.assertEqual(preserved.read_bytes(), b"external file\r\n")


if __name__ == "__main__":
    unittest.main()
