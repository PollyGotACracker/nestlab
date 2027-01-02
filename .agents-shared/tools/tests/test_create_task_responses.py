"""응답 템플릿 입력으로 만든 최종 응답과 템플릿 검사에 따른 생성 거부를 검증한다."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_response_generator.index import response_text
import sub_docs

SCRIPT = Path(__file__).resolve().parents[1] / "task_response_generator/index.py"


class CreateTaskResponses(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    # 표준 입력으로 응답 생성 스크립트를 실행한다.
    def run_script(self, form, content):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), form],
                              cwd=self.root, input=content, capture_output=True, text=True, encoding="utf-8")

    # 작업 로그 없이 동적 테스트 요청을 생성하고 잘못된 출처나 입력 형식은 거부한다.
    def test_measure_without_status(self):
        fields = ["검증", "1", "설치", "임시 환경", "사전", "도구", "커맨드 실행", "없음",
                  "없음", "종료 코드", "환경에 따라 결과가 다르다", "https://example.com/a"]
        result = self.run_script("common-measure", json.dumps(fields))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- 검증: 구현안 1. 설치", result.stdout)
        for value in (fields[:-1] + ["missing.md:99"], fields[:-1], {}):
            with self.subTest(value=value):
                failed = self.run_script("common-measure", json.dumps(value))
                self.assertEqual(failed.returncode, 2)
                self.assertFalse(failed.stdout)
        self.assertFalse((self.root / ".agent-logs").exists())

    # 안내 절은 원문 그대로 한 번 출력하고, 요구사항 기록 대상과 입력 칸에서 제외한다.
    def test_guide_section_excluded(self):
        stop = response_text(self.root, "common-stop", json.dumps(
            ["선택 필요", "로그 모듈 수정", "형식 선택", "https://example.com/a", "구현안 1", "A 형식", "모듈 하나 변경"]))
        self.assertEqual(stop.count("<사용자정의 계획>"), 1)
        self.assertEqual(stop.count("## 📌 안내: 작업 중단 및 후속 작업 선택"), 1)
        self.assertIn("```text\n0. <사용자정의 계획>\n```", stop)

    # 코드 블록과 본문 문장의 `안내:`는 절 경계가 아니고, 제목에 `안내:`가 없는 절은 검사 범위에 남는다.
    def test_guide_boundary(self):
        text = "안내: 문장\n\n```text\n## 안내: 예시\n```\n\n## 요구사항 목록\n\n- 요구사항 1. 값\n  목표: 값"
        self.assertEqual(sub_docs.without_guide(text), text)
        guide = "## 📌 안내: 확인\n\n안내 문장\n\n### 하위\n\n## 요구사항 목록\n\n- 요구사항 1. 값\n  목표: 값"
        self.assertEqual(sub_docs.without_guide(guide), "## 요구사항 목록\n\n- 요구사항 1. 값\n  목표: 값")

    # 질문과 계획 템플릿도 표준 입력 순서대로 생성한다.
    def test_question_and_plan(self):
        question = response_text(self.root, "question-task", json.dumps(["검사", "ID", "제목", "계획"]))
        self.assertIn("- ID: 제목, 계획", question)
        design = response_text(self.root, "plan-design", json.dumps(["1", "제목", "질문", "의견", "합의", "논의", "https://example.com"]))
        self.assertIn("요구사항 1. 제목", design)
        for name in ("plan-report", "plan-design", "plan-implement", "plan-confirmed", "plan-request",
                     "implement-progress", "implement-complete"):
            self.assertIn(name, sub_docs.RESPONSE_TEMPLATES)

    # 응답 템플릿 출력은 원본 템플릿을 그대로 출력하고 파일을 생성하지 않는다.
    def test_print_templates(self):
        before = sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*"))
        for name in sub_docs.RESPONSE_TEMPLATES:
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--print", name],
                                    cwd=self.root, check=True, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.stdout, sub_docs.template_text(name) + "\n")
        self.assertEqual(sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*")), before)

    # 목록 줄 자리에 배열을 넣으면 줄을 반복하고, 배열이 아니면 그 줄 하나만 쓴다.
    def test_repeat_list_line(self):
        head = ["선택 필요", "로그 모듈 수정", "형식 선택", "https://example.com/a", "구현안 1"]
        two = response_text(self.root, "common-stop", json.dumps(head + [[["A 형식", "모듈 하나 변경"], ["B 형식", "모듈 둘 변경"]]]))
        self.assertIn("1. A 형식: 모듈 하나 변경\n2. B 형식: 모듈 둘 변경", two)
        one = response_text(self.root, "common-stop", json.dumps(head + ["A 형식", "모듈 하나 변경"]))
        self.assertIn("1. A 형식: 모듈 하나 변경", one)
        self.assertNotIn("2. ", one)


if __name__ == "__main__":
    unittest.main()
