"""문서 전체의 문장 검사와 Markdown 문법별 판정 범위를 검증한다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from document_validator.sub_sentence import check_sentence


class SentenceTests(unittest.TestCase):
    # 의문형 어미는 제목 중간에서도 검출하고 기술 용어인 인가는 허용한다.
    def test_titles(self):
        for title in ("무엇인가", "어떻게 동작하는가", "적절한가", "가능한가요", "무엇인가에 관한 설명",
                      "어떻게 동작하는가에 대한 설명", "문서를 연다", "파일을 쓴다", "값을 바꾼다",
                      "작업이 끝났다", "버튼을 누르세요", "설정값이 크다", "설정을 저장합니다"):
            with self.subTest(title=title):
                self.assertEqual(check_sentence("## " + title)[0][:2], (1, "오류"))
        self.assertEqual(check_sentence("접근 인가\n===\n\n## 동작 원리"), [])
        self.assertEqual(check_sentence("#### Test Case"), [])
        self.assertEqual(check_sentence("Test Case 목록\n문서를 연다.\n## 설정이 필요한 이유"), [])
        self.assertEqual(check_sentence("무엇인가\n---")[0][:2], (1, "오류"))

    # 인용과 예시를 건너뛰어도 본문 행 번호가 유지된다.
    def test_markdown(self):
        lines = ["---", "title: 하겠습니다", "---", "~~~text", "## 무엇인가", "~~~",
                 "> 하겠습니다.", "<!--", "하겠습니다.", "-->", "`해야 합니다`", "작업하겠습니다."]
        self.assertEqual([(n, level) for n, level, _ in check_sentence("\n".join(lines))], [(12, "오류")])

    # 복합 용어별 권장 표기와 일반 용례를 구분한다.
    def test_case_terms(self):
        for text, expected in (("시험 사례", "테스트 케이스"), ("테스트사례를", "Test Case"),
                               ("## 경계 사례", "엣지 케이스"),
                               ("| 사용 사례 |", "유스케이스"), ("사용사례", "Use Case")):
            with self.subTest(text=text):
                issue, = check_sentence(text)
                self.assertEqual(issue[:2], (1, "오류"))
                self.assertIn(expected, issue[2])
        self.assertEqual([level for _, level, _ in check_sentence("시험 사례와 사례 1")], ["오류", "검토"])
        self.assertEqual(check_sentence("Case 케이스 Test Case 테스트 케이스 Edge Case 엣지 케이스 Use Case 유스케이스"), [])
        self.assertEqual(check_sentence("사용자 사례\n> 사용 사례\n~~~text\n시험 사례\n~~~"), [])

    # 단독 문장과 연속 문장에서 같은 부정 표현을 한 번씩 검출한다.
    def test_negative_ending(self):
        body = "색상을 지정하지 않는다.\n설정을 읽는다. 값을 변경하지 않는다.\n`하지 않는다`"
        self.assertEqual([(n, kind) for n, kind, _ in check_sentence(body)], [(1, "검토"), (2, "검토")])

    # 직접 검출하는 표현과 문맥을 검토하는 표현의 판정을 대조한다.
    def test_rules(self):
        for level, samples in (
            ("오류", ("내용을 짚는다", "작업 — 기록", "화면을 그린다", "하겠습니다",
                    "환경상 검증하지 못했다", "결과가 보여진다", "조사를 진행한다")),
            ("검토", ("파일·문서", "A가 아니라 B", "근거가 부족하다",
                    "다만, 예시다.", "기능은 빠르다. 기능은 작다."))):
            for text in samples:
                with self.subTest(text=text):
                    self.assertIn(level, [kind for _, kind, _ in check_sentence(text)])
        self.assertEqual(check_sentence("내·외부 경로를 검사한다."), [])
        self.assertTrue(check_sentence("가" * 250 + "\n" + "나" * 251))

    # 경로는 익명화 여부와 Markdown 형식에 관계없이 검토 대상으로 분류한다.
    def test_home_paths(self):
        for path in ("~/project", "/home/<user>/project", r"%USERPROFILE%\project", "$HOME/project",
                     r"C:\Users\demo\project", "/Users/demo/project", "$env:USERPROFILE/project"):
            with self.subTest(path=path):
                issues = check_sentence(f"{path}\n~~~text\nError: {path}\n~~~\n> {path}")
                self.assertEqual([(n, level) for n, level, _ in issues], [(1, "검토"), (3, "검토"), (5, "검토")])
                self.assertNotIn(path, str(issues))
        self.assertEqual(check_sentence("docs/home/example.md\nhttps://example.com/home/demo"), [])

    # 감지한 경로와 식별자의 원문을 검사 결과에 노출하지 않는다.
    def test_private(self):
        for value in ("user@domain.test", "/home/sample/file", "session_id: abcdefgh"):
            result = check_sentence(value)
            self.assertTrue(result)
            self.assertNotIn(value, str(result))
