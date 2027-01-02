"""선택한 문서 생성, 절 기록과 기존 파일 보존을 검증한다."""
import sys
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_log_manager.index import create, write_section
import sub_docs

TASK = "20261106-130000-example"


class CreateTaskDocs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_kinds_and_existing_bytes(self):
        status, = create(self.root, TASK, "한글 제목")
        self.assertEqual(list(status.parent.iterdir()), [status])
        research, refute, implement = create(self.root, TASK, "한글 제목", ("research", "refute", "implement", "implement"))
        self.assertEqual([research.name, refute.name, implement.name], ["research.md", "refute.md", "implement.md"])
        text = status.read_text(encoding="utf-8")
        self.assertIn("# 한글 제목\n", text)
        self.assertRegex(text, rf"- 작업 ID: {TASK}\n- 생성 시각: \d{{4}}\.\d\d\.\d\d \d\d:\d\d:\d\d\n- 완료 시각: 없음\n- 작업 단계: 계획")
        self.assertIn("# 조사 문서\n", research.read_text(encoding="utf-8"))
        self.assertIn("# 반증 문서", refute.read_text(encoding="utf-8"))
        self.assertIn("# 구현 문서", implement.read_text(encoding="utf-8"))
        self.assertEqual(sub_docs.missing_titles(implement.read_text(encoding="utf-8"), "implement"), [])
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
        preserved = resolve(self.root) / "outside.md"
        preserved.write_bytes(b"external file\r\n")

        # 구현 문서만 작업 폴더 밖을 가리키도록 한다.
        def redirect(path):
            return preserved if path.name == "implement.md" else resolve(path)

        with patch.object(Path, "resolve", redirect), self.assertRaises(ValueError):
            create(self.root, TASK, "제목", ("status", "implement"))
        self.assertFalse((self.root / ".agent-logs").exists())
        self.assertEqual(preserved.read_bytes(), b"external file\r\n")

    def test_invalid_id_and_title(self):
        for task in ("", "../escape", TASK + "/../escape", "20261106-130000-../escape"):
            with self.subTest(task=task), self.assertRaises(ValueError):
                create(self.root, task, "제목")
        for title in ("", "제목\n## 절"):
            with self.assertRaises(ValueError):
                create(self.root, TASK, title)
        self.assertFalse((self.root / ".agent-logs").exists())

    def test_external_project_cli(self):
        script = Path(__file__).resolve().parents[1] / "task_log_manager/index.py"
        command = [sys.executable, "-B", "-X", "utf8", str(script), "-t", TASK,
                   "-T", "외부 프로젝트", "-r", str(self.root)]
        subprocess.run(command, cwd=self.root, check=True, capture_output=True, text=True, encoding="utf-8")
        status = self.root / ".agent-logs" / "task" / TASK / "status.md"
        self.assertIn("# 외부 프로젝트", status.read_text(encoding="utf-8"))
        shown = subprocess.run([*command[:7], "--show", "-r", str(self.root)], check=True,
                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(shown.stdout, status.read_text(encoding="utf-8"))
        status.write_bytes(b"existing bytes\r\n")
        subprocess.run([*command, "research", "refute"], cwd=self.root, check=True, capture_output=True)
        self.assertEqual(sorted(p.name for p in status.parent.iterdir()), ["refute.md", "research.md", "status.md"])
        self.assertEqual(status.read_bytes(), b"existing bytes\r\n")
        self.assertFalse((self.root / ".agents-shared").exists())

    # 절의 추가와 교체, 칸 변경은 형식을 유지하고 색인과 완료 시각에 반영한다.
    def test_write_status(self):
        status, = create(self.root, TASK, "기록")
        write = lambda *args, **options: write_section(self.root, TASK, "status", *args, **options)
        write("진행 상황", ["구현을 시작했다.", "  - 하위 내용"])
        write("진행 상황", ["- 2026-11-06 13:00:00: 이전 기록"])
        write("다음 작업", ["worker가 검증한다."], replace=True)
        write("작업 단계", ["검증"])
        text = status.read_text(encoding="utf-8")
        self.assertRegex(text, r"### 진행 상황\n\n- \d{4}-\d\d-\d\d \d\d:\d\d:\d\d: 구현을 시작했다\.\n  - 하위 내용\n"
                               r"- 2026-11-06 13:00:00: 이전 기록\n\n### 다음 작업\n\nworker가 검증한다\.\n\n## 검증 결과\n")
        index = self.root / ".agent-logs/task/index.md"
        self.assertIn(f"({TASK}/status.md), 검증", index.read_text(encoding="utf-8"))
        write("작업 단계", ["완료"])
        self.assertRegex(status.read_text(encoding="utf-8"), r"- 완료 시각: \d{4}\.\d\d\.\d\d")
        self.assertNotIn(", 검증", index.read_text(encoding="utf-8"))

        # 완료한 작업을 재개하면 완료 시각과 색인 위치를 되돌린다.
        write("작업 단계", ["구현"])
        self.assertIn("- 완료 시각: 없음\n", status.read_text(encoding="utf-8"))
        self.assertIn(f"({TASK}/status.md), 구현", index.read_text(encoding="utf-8").split("## 완료 작업 목록")[0])

        # 색인 형식이 손상되면 문서를 저장하지 않는다.
        before = status.read_bytes()
        with patch("sub_task_docs.refresh_index", side_effect=OSError("색인 저장 실패")):
            with self.assertRaises(OSError):
                write("작업 단계", ["검증"])
        self.assertEqual(status.read_bytes(), before)
        index.write_text("# Task Index\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            write("작업 단계", ["검증"])
        self.assertEqual(status.read_bytes(), before)

    # 미작성 칸은 이름이 같은 칸만 바꾸고, 코드 블록과 표는 원문을 유지한다.
    def test_add_keeps_unwritten_fields(self):
        create(self.root, TASK, "기록")
        create(self.root, TASK, "기록", ("implement",))
        write = lambda name, *values, kind="status": write_section(self.root, TASK, kind, name, list(values)).read_text(encoding="utf-8")
        write("원인 분석", "- 원인: 첫 원인", "  - 출처: a.py:1")
        text = write("원인 분석", "- 원인: 둘째 원인", "  - 근거 내용: 로그", "  - 출처: b.py:2")
        self.assertRegex(text, r"- 원인: 첫 원인\n  - 근거 내용: <내용>\n  - 출처: a\.py:1\n  - 한계: <.+\n"
                               r"- 원인: 둘째 원인\n  - 근거 내용: 로그\n  - 출처: b\.py:2\n\n## ")
        text = write("진행 상황", "실행했다.", "```text", "- 출력", "```")
        self.assertRegex(text, r"### 진행 상황\n\n- [\d: -]+: 실행했다\.\n```text\n- 출력\n```\n\n### 다음 작업")
        self.assertIn("## 기존 흐름\n\n```text\na → b (a.py:1)\n```\n\n## 승인", write("기존 흐름", "```text", "a → b (a.py:1)", "```"))
        text = write("구현안 1. 수정/Test Case", "| 허용 | 입력 | `cmd` | 출력 없음 |", kind="implement")
        self.assertRegex(text, r"- 차단 동작: <있음 \| 없음>\n\n\|.+종류.+\n\|.+\n\| 허용 \| 입력 \| `cmd` \| 출력 없음 \|\n\n## 작업 계획")

    # 줄바꿈으로 해석되는 문자가 있어도 지정한 절에만 기록한다.
    def test_add_unicode_line_separator(self):
        create(self.root, TASK, "기록")
        write = lambda name, value: write_section(self.root, TASK, "status", name, [value]).read_text(encoding="utf-8")
        write("재검토 조건", "첫 줄\u2028둘째 줄")
        text = write("다음 작업", "재개한다.")
        self.assertIn("## 재검토 조건\n\n- 첫 줄\n- 둘째 줄\n\n## 프로젝트 환경", text)
        self.assertIn("### 다음 작업\n\n- 재개한다.\n\n## 검증 결과", text)

    # 없는 번호 절은 템플릿으로 생성하고 같은 이름의 하위 절은 상위 절로 구분한다.
    def test_write_numbered_section(self):
        implement, = create(self.root, TASK, "구현", ("implement",))
        for number in (1, 2):
            write_section(self.root, TASK, "implement", f"구현안 {number}. 항목/목표", [f"목표 {number}"])
        text = implement.read_text(encoding="utf-8")
        self.assertNotIn("구현안 <번호>", text.split("## 작업 계획")[0].replace("요구사항 <번호>", ""))
        for number in (1, 2):
            self.assertIn(f"- 목표 {number}\n", sub_docs.section(text, f"구현안 {number}. 항목"))
        with self.assertRaisesRegex(ValueError, "여러 개"):
            write_section(self.root, TASK, "implement", "목표", ["목표"])
        with self.assertRaisesRegex(ValueError, "같은 번호"):
            write_section(self.root, TASK, "implement", "구현안 2. 다른 항목/목표", ["목표"])

        # 이름이 비슷한 조사 결과 절과 구분하여 조사 계획에 추가한다.
        research, = create(self.root, TASK, "조사", ("research",))
        for number in (1, 2):
            write_section(self.root, TASK, "research", f"조사 {number}. 항목", [f"- 질문: 질문 {number}"])
        plan = research.read_text(encoding="utf-8").split("## 조사 결과")[0]
        self.assertRegex(plan, r"### 조사 1\. 항목\n\n- 질문: 질문 1\n[\s\S]+### 조사 2\. 항목\n\n- 질문: 질문 2\n")

    # 형식 검사에 실패한 내용과 잘못된 절은 기존 파일을 변경하지 않는다.
    def test_write_rejects_invalid_content(self):
        status, = create(self.root, TASK, "기록")
        before = status.read_bytes()
        for name, values in (("없는 절", ["내용"]), ("작업 단계", ["보류"]), ("완료 시각", ["2026.11.06 13:00:00"]),
                             ("원인 분석", ["- 원인: 출처 없는 원인"]), ("진행 상황", ["내용\n## 새 절"]), ("진행 상황", [""])):
            with self.subTest(name=name, values=values), self.assertRaises(ValueError):
                write_section(self.root, TASK, "status", name, values)
        self.assertEqual(status.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "`없는 절` 절이 없습니다"):
            write_section(self.root, TASK, "status", "없는 절", ["내용"])
        with self.assertRaisesRegex(ValueError, "문서 종류는"):
            write_section(self.root, TASK, "review", "조사 계획", ["내용"])
        with self.assertRaisesRegex(ValueError, "문서가 없습니다"):
            write_section(self.root, TASK, "research", "조사 계획", ["내용"])

    # CLI는 기록 대상과 생성 제목을 함께 지정한 호출을 거부한다.
    def test_write_cli(self):
        status, = create(self.root, TASK, "기록")
        script = Path(__file__).resolve().parents[1] / "task_log_manager/index.py"
        run = lambda *args: subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), "-t", TASK, "-r", str(self.root), *args],
                                           capture_output=True, text=True, encoding="utf-8")
        result = run("-s", "다음 작업", "-c", "재개한다.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(status.name, result.stdout)
        self.assertIn("### 다음 작업\n\n재개한다.\n", status.read_text(encoding="utf-8"))
        for args in (("-s", "다음 작업"), ("-T", "제목", "-s", "다음 작업", "-c", "내용"), ("-a", "내용"), ()):
            with self.subTest(args=args):
                self.assertEqual(run(*args).returncode, 2)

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


if __name__ == "__main__":
    unittest.main()
