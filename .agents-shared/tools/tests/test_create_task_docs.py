"""선택한 문서 생성과 경로 및 기존 파일 보존을 검증한다."""
import sys
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_document_generator.index import create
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
            for kind, name in {"state": "status", "input": "implement", "research": "research", "refute": "refute"}.items():
                with self.subTest(kind=kind, name=name):
                    expected = (templates / f"log-{name}.md").read_text(encoding="utf-8").rstrip("\n")
                    self.assertEqual(sub_docs.template_text(kind), expected)
                    self.assertEqual(sub_docs.template_text(name), expected)

    def test_kinds_and_existing_bytes_without_skills(self):
        with patch.object(sub_docs, "SKILLS", self.root / "missing-skills"):
            status, = create(self.root, TASK, "한글 제목")
            self.assertEqual(list(status.parent.iterdir()), [status])
            research, refute, implement = create(self.root, TASK, "한글 제목", ("research", "refute", "implement", "implement"))
            self.assertEqual([research.name, refute.name, implement.name], ["research.md", "refute.md", "implement.md"])
            text = status.read_text(encoding="utf-8")
            self.assertIn("# 한글 제목\n", text)
            self.assertRegex(text, rf"- 작업 ID: {TASK}\n- 생성 시각: \d{{4}}\.\d\d\.\d\d \d\d:\d\d:\d\d\n- 완료 시각: 없음\n- 작업 단계: 진행 중")
            self.assertNotIn("- 작업 상태:", text)
            self.assertIn("# 조사 문서\n", research.read_text(encoding="utf-8"))
            self.assertIn("# 반증 문서", refute.read_text(encoding="utf-8"))
            self.assertIn("# 구현 문서", implement.read_text(encoding="utf-8"))
            self.assertEqual(sub_docs.missing_titles(implement.read_text(encoding="utf-8"), "implement"), [])
            fields = {"요구사항": "요구사항 3. 요청", "목표": "확정 목표.", "문제": "문제",
                      "대상": "파일", "범위": "수정", "경계": "없음", "구현 내용": "구현한다.",
                      "기대 결과": "확정 결과.", "한계": "없음 (출처: https://example.com/a)", "잠재 위험": "없음",
                      "사후 실측": "Stop hook 실측", "사후 실측 사유": "모델 응답 확인"}
            body = sub_spec.apply(sub_docs.section(implement.read_text(encoding="utf-8"), "구현안 목록"),
                                  [("confirm", 1, "요구", fields, "2026-11-16 10:00:00")], {1: "요구"})
            self.assertTrue(sub_spec.cells(body)[1].startswith("2026-11-16 10:00:00\n--\n- 확정 결과.\n--\n"))
            self.assertIn("### 구현안 1. 요구\n", body)
            for cell in ("#### 목표\n\n- 확정 목표.\n", "#### 기대 결과\n\n- 확정 결과.\n", "#### 한계\n\n- 없음 (출처: https://example.com/a)\n",
                         "#### 사후 실측\n\n- Stop hook 실측\n", "#### 사후 실측 사유\n\n- 모델 응답 확인\n"):
                self.assertIn(cell, body)
            self.assertNotIn("## 문제 정의", text)
            index = (self.root / ".agent-logs/task/index.md").read_text(encoding="utf-8")
            self.assertIn(f"- [한글 제목]({TASK}/status.md)", index.split("## 미완료 작업")[0])

            # 다시 생성해도 기존 문서를 보존하고, 알 수 없는 문서 종류는 거부한다.
            status.write_bytes(b"existing\r\nbytes")
            self.assertEqual(create(self.root, TASK, "변경 제목"), [])
            self.assertEqual(status.read_bytes(), b"existing\r\nbytes")
            with self.assertRaises(ValueError):
                create(self.root, TASK, "제목", ("review",))

    # 추가 문서만 요청하면 경과 문서나 해당 문서로 연결하는 색인을 생성하지 않는다.
    def test_research_only(self):
        research, = create(self.root, TASK, "조사", ("research",))
        self.assertEqual(research.name, "research.md")
        self.assertEqual(list(research.parent.iterdir()), [research])
        self.assertFalse((research.parent.parent / "index.md").exists())
        status, = create(self.root, TASK, "조사")
        self.assertIn(TASK, (status.parent.parent / "index.md").read_text(encoding="utf-8"))

    # 링크 생성 권한과 무관하게 저장소 안의 로그 폴더 외부로 연결된 경로를 거부한다.
    def test_redirected_document(self):
        resolve = Path.resolve

        # 구현 문서만 작업 폴더 밖을 가리키도록 한다.
        def redirect(path):
            return resolve(self.root) / "outside.md" if path.name == "implement.md" else resolve(path)

        with patch.object(Path, "resolve", redirect), self.assertRaises(ValueError):
            create(self.root, TASK, "제목", ("status", "implement"))
        self.assertFalse((self.root / ".agent-logs").exists())

    def test_invalid_id_and_title(self):
        for task in ("", "../escape", TASK + "/../escape", "20261106-130000-../escape"):
            with self.subTest(task=task), self.assertRaises(ValueError):
                create(self.root, task, "제목")
        for title in ("", "제목\n## 절"):
            with self.assertRaises(ValueError):
                create(self.root, TASK, title)
        self.assertFalse((self.root / ".agent-logs").exists())

    def test_external_project_cli(self):
        script = Path(__file__).resolve().parents[1] / "task_document_generator/index.py"
        command = [sys.executable, "-B", "-X", "utf8", str(script), "-t", TASK,
                   "-T", "외부 프로젝트", "-r", str(self.root)]
        subprocess.run(command, cwd=self.root, check=True, capture_output=True, text=True, encoding="utf-8")
        status = self.root / ".agent-logs" / "task" / TASK / "status.md"
        self.assertIn("# 외부 프로젝트", status.read_text(encoding="utf-8"))
        status.write_bytes(b"existing bytes\r\n")
        subprocess.run([*command, "research", "refute"], cwd=self.root, check=True, capture_output=True)
        self.assertEqual(sorted(p.name for p in status.parent.iterdir()), ["refute.md", "research.md", "status.md"])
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
                    create(self.root, TASK, "제목")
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
                create(self.root, TASK, "제목")
            self.assertEqual(preserved.read_bytes(), b"external file\r\n")


if __name__ == "__main__":
    unittest.main()
