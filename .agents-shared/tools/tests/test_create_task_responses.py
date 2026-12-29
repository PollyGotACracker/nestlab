"""응답 템플릿 입력으로 만든 최종 응답과 템플릿 검사에 따른 생성 거부를 검증한다."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from create_task_docs import create
from create_task_responses import response_text
from sub_record import record_requirements
import sub_docs
import sub_form

TASK = "20261106-130000-example"
SCRIPT = Path(__file__).resolve().parents[1] / "create_task_responses.py"
# 템플릿 검사를 통과하는 자리표시자 값이다. 출처 자리는 URL, 번호 자리는 숫자, 구현 내용 자리는 백틱 표기 값이다.
IMPLEMENTATION = "<구현안의 구체적 작업 내용>"
# 생성기가 이름과 목표를 채울 때 읽는 경과 문서 요구사항 목록 원문이다.
REQUIREMENTS = {1: "- 요구사항 1. 값\n  목표: 값", 3: "- 요구사항 3. 출처 목록 검사\n  목표: 출처를 검사한다."}
sample = lambda placeholder: ("https://example.com/a" if "URL" in placeholder else "1" if "번호" in placeholder
                              else "`a.py` 수정" if placeholder == IMPLEMENTATION else "값")


class CreateTaskResponses(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        create(self.root, TASK, "시험", "plan")
        self.status = self.root / ".agent-logs" / "task" / TASK / "status.md"
        record_requirements(self.status, REQUIREMENTS)

    # 표준 입력으로 응답 생성 스크립트를 실행한다.
    def run_script(self, form, content):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), form],
                              cwd=self.root, input=content, capture_output=True, text=True, encoding="utf-8")

    # 설계 논의의 모든 출처를 검사하고 거부한 응답은 출력하지 않는다.
    def test_design_sources(self):
        (self.root / "a.md").write_text("근거", encoding="utf-8")
        fields = ["3", "사용자 의견과 쟁점", "다른 관점과 근거", "없음", "남은 쟁점"]
        out = response_text(self.root, "plan-design", json.dumps(fields + ["a.md:1\n- https://example.com/a"]))
        self.assertIn("## 합의된 사항\n\n없음\n\n## 다음 논의", out)
        self.assertIn("## 출처\n\n- a.md:1\n- https://example.com/a", out)
        for number in ("", "오류"):
            with self.subTest(number=number), self.assertRaises(ValueError):
                response_text(self.root, "plan-design", json.dumps([number, *fields[1:], "a.md:1"]))
        for extra in ([], [""], ["없음"], ["a.md:2"], ["missing.md:1"], ["a.md:1\n문단"], ["a.md:1\n- 잘못된 출처"]):
            with self.subTest(extra=extra):
                result = self.run_script("plan-design", json.dumps(fields + extra))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr)

    # 직접 제안과 설계 논의, 구현 진행의 출력과 단계에 맞지 않는 템플릿의 거부를 확인한다.
    def test_response_command(self):
        proposal = self.run_script("plan-report", json.dumps(["표기", "3", "어떤 표기가 다른가?", "두 문서의 이름이 다르다.", "이름을 통일한다."]))
        self.assertTrue(proposal.stdout.startswith("[plan: report]\n"), proposal.stderr)
        self.assertIn("- 요구사항: 요구사항 3. 출처 목록 검사\n", proposal.stdout)
        self.assertIn("### 조사 결과 요약\n\n두 문서의 이름이 다르다.", proposal.stdout)
        self.assertNotIn("비교표", proposal.stdout)
        design = self.run_script("plan-design", json.dumps(["3", "사용자 의견과 쟁점", "다른 관점과 근거", "사용자가 동의한 내용", "남은 쟁점", "https://example.com/a"]))
        self.assertIn("[plan: design]\n\n## 설계 논의\n\n- 요구사항: 요구사항 3. 출처 목록 검사\n\n사용자 의견과 쟁점\n\n다른 관점과 근거", design.stdout)
        self.assertNotIn("## 설계안", design.stdout)
        self.assertIn("## 합의된 사항\n\n사용자가 동의한 내용\n\n## 다음 논의\n\n남은 쟁점", design.stdout)
        self.assertIn("## 출처\n\n- https://example.com/a", design.stdout)
        self.assertNotEqual(self.run_script("plan-design", "[]").returncode, 0)
        self.assertNotEqual(self.run_script("implement-progress", "진행").returncode, 0)
        template = sub_docs.strip_comments(sub_docs.template_text("implement-complete"))
        report = json.dumps([sample(n) for n in re.findall(r"<[^<>\n]+>", template)])
        self.assertNotEqual(self.run_script("implement-complete", report).returncode, 0)
        self.status.write_text("- 작업 단계: 구현\n", encoding="utf-8")
        body = "첫 줄\n\n## 임의 제목\n- 두 번째 줄"
        self.assertEqual(self.run_script("implement-progress", body).stdout, "[implement: progress]\n\n" + body + "\n")
        self.assertTrue(self.run_script("implement-complete", report).stdout.startswith("[implement: complete]\n"))
        self.assertNotEqual(self.run_script("plan-implement", "").returncode, 0)
        self.assertNotEqual(self.run_script("plan-report", "[]").returncode, 0)
        self.status.write_text("- 작업 단계: 완료\n", encoding="utf-8")
        self.assertNotEqual(self.run_script("implement-complete", report).returncode, 0)

    # 출처가 실재하지 않는 값은 템플릿 검사에 통과하지 못해 응답을 출력하지 않고, 같은 칸이 URL이면 출력한다.
    def test_template_check_blocks_response(self):
        template = sub_docs.without_guide(sub_docs.strip_comments(sub_docs.template_text("plan-confirmed")))
        names = re.findall(r"<[^<>\n]+>", template)
        values = [sample(n) for n in names]
        self.assertEqual(self.run_script("plan-confirmed", json.dumps(values)).returncode, 0)
        limit = names.index("<설계 자체의 제약 | 없음>")
        values[limit], values[limit + 1] = "제약", "출처 아님"
        blocked = self.run_script("plan-confirmed", json.dumps(values))
        self.assertEqual(blocked.returncode, 2)
        self.assertEqual(blocked.stdout, "")
        self.assertIn("템플릿 검사", blocked.stderr)

    # 구현안별 값 배열 목록은 확정 방법 절 한 번과 구현안 절 여러 개로 출력하고, 값 배열 하나는 구현안 하나를 출력한다.
    def test_confirmed_items(self):
        names = re.findall(r"<[^<>\n]+>", sub_docs.without_guide(sub_docs.strip_comments(sub_docs.template_text("plan-confirmed"))))
        first, second = [sample(n) for n in names], [sample(n) for n in names]
        second[:2] = ["2", "두 번째"]
        both = response_text(self.root, "plan-confirmed", json.dumps([first, second]))
        self.assertEqual(both.count("## 📌 안내: 구현안 확정"), 1)
        self.assertEqual(re.findall(r"(?m)^## 구현안 \d+\. .+$", both), ["## 구현안 1. 값", "## 구현안 2. 두 번째"])
        one = response_text(self.root, "plan-confirmed", json.dumps(first))
        self.assertEqual(one.count("## 📌 안내: 구현안 확정"), 1)
        self.assertEqual(re.findall(r"(?m)^## 구현안 \d+\. .+$", one), ["## 구현안 1. 값"])

    # 조사 결과 보고, 설계 논의와 구현안의 요구사항 이름과 목표는 경과 문서 값으로 채우고, 기록에 없는 번호는 생성하지 않는다.
    def test_requirement_filled_from_status(self):
        names = re.findall(r"<[^<>\n]+>", sub_docs.without_guide(sub_docs.strip_comments(sub_docs.template_text("plan-confirmed"))))
        values = [sample(n) for n in names]
        values[names.index("<번호>", 2)] = "3"
        shown = response_text(self.root, "plan-confirmed", json.dumps(values))
        self.assertIn("- 요구사항: 요구사항 3. 출처 목록 검사\n- 목표: 출처를 검사한다.", shown)
        self.assertNotIn("{요구사항", shown)
        values[names.index("<번호>", 2)] = "9"
        design = ["9", "의견", "근거", "없음", "없음", "https://example.com/a"]
        for form, data in (("plan-confirmed", values), ("plan-design", design),
                           ("plan-report", ["표기", "9", "질문", "요약", "의견"])):
            with self.subTest(form=form), self.assertRaisesRegex(ValueError, "요구사항 9"):
                response_text(self.root, form, json.dumps(data))

    # 구현 내용에 백틱, 코드 블록 또는 diff hunk 머리줄이 없는 구현안이 하나라도 있으면 응답을 생성하지 않는다.
    def test_implementation_code_mark(self):
        names = re.findall(r"<[^<>\n]+>", sub_docs.without_guide(sub_docs.strip_comments(sub_docs.template_text("plan-confirmed"))))

        def item(implementation, number="1", **cells):
            row = [cells.get(n, sample(n)) for n in names]
            row[:2], row[names.index(IMPLEMENTATION)] = [number, f"구현안 {number}"], implementation
            return row

        for implementation in ("`a.py` 수정", "수정\n\n  ```python\n  # 주석\n  ```", "수정\n\n  ~~~\n  x = 1\n  ~~~",
                               "수정\n  @@ -1,2 +1,3 @@\n  -a\n  +b"):
            with self.subTest(implementation=implementation):
                self.assertIn(implementation, response_text(self.root, "plan-confirmed", json.dumps(item(implementation))))
        expected = "<목표를 달성했을 때 기대되는 결과로, 구현안의 구체적 작업 내용과 대응하여 설명>"
        for values in (item("수정"), item("수정", **{expected: "`a.py` 결과"}), [item("`a.py` 수정"), item("수정", "2")]):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, "구현 내용의 백틱, 코드 블록 또는 diff"):
                response_text(self.root, "plan-confirmed", json.dumps(values))

    # 안내 절은 원문 그대로 한 번 출력하고, 요구사항 기록 대상과 입력 칸에서 제외한다.
    def test_guide_section_excluded(self):
        stop = response_text(self.root, "common-stop", json.dumps(
            ["선택 필요", "로그 모듈 수정", "형식 선택", "https://example.com/a", "구현안 1", "A 형식", "모듈 하나 변경"]))
        self.assertEqual(stop.count("<사용자정의 계획>"), 1)
        self.assertEqual(stop.count("## 📌 안내: 작업 중단 및 후속 작업 선택"), 1)
        self.assertIn("```text\n0. <사용자정의 계획>\n```", stop)
        request = response_text(self.root, "plan-request", json.dumps(["3", "첫째", "첫째 목표", "4", "둘째", "둘째 목표"]))
        self.assertEqual(request.count("## 📌 안내: 요구사항 확인"), 1)
        self.assertEqual(list(sub_form.report_items(request)), [3, 4])
        for title in ("안내:", "사용자 안내:"):
            with self.subTest(title=title):
                renamed = request.replace("📌 안내:", title)
                self.assertEqual(list(sub_form.report_items(renamed)), [3, 4])
                self.assertEqual(sub_form.form_gap(sub_form.body_of(renamed), "plan-request", renamed), [])

    # 코드 블록과 본문 문장의 `안내:`는 절 경계가 아니고, 제목에 `안내:`가 없는 절은 검사 범위에 남는다.
    def test_guide_boundary(self):
        text = "안내: 문장\n\n```text\n## 안내: 예시\n```\n\n## 요구사항 목록\n\n- 요구사항 1. 값\n  목표: 값"
        self.assertEqual(sub_docs.without_guide(text), text)
        self.assertEqual(list(sub_form.report_items(text)), [1])
        guide = "## 📌 안내: 확인\n\n안내 문장\n\n### 하위\n\n## 요구사항 목록\n\n- 요구사항 1. 값\n  목표: 값"
        self.assertEqual(sub_docs.without_guide(guide), "## 요구사항 목록\n\n- 요구사항 1. 값\n  목표: 값")
        plain = "[plan: request]\n\n## 안내\n\n본문\n\n## 요구사항 목록\n\n- 요구사항 1. 값"
        self.assertEqual(sub_form.report_items(plain), {})
        self.assertTrue(sub_form.form_gap(sub_form.body_of(plain), "plan-request", plain))

    # 같은 요구사항 번호나 목표 줄이 빠진 요구사항 보고는 안내 절이 있어도 생성하지 않는다.
    def test_request_with_guide_rejected(self):
        with self.assertRaisesRegex(ValueError, "요구사항 목록"):
            response_text(self.root, "plan-request", json.dumps(["3", "첫째", "첫째 목표", "3", "둘째", "둘째 목표"]))
        broken = "[plan: request]\n\n## 📌 안내: 확인\n\n본문\n\n## 요구사항 목록\n\n- 요구사항 1. 값\n"
        self.assertEqual(sub_form.report_items(broken), {})
        self.assertTrue(sub_form.form_gap(sub_form.body_of(broken), "plan-request", broken))

    # 응답 템플릿 출력은 원본 템플릿을 그대로 출력하고 파일을 생성하지 않는다.
    def test_print_templates(self):
        before = sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*"))
        for name in sub_docs.RESPONSE_TEMPLATES:
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--print-template", name],
                                    cwd=self.root, check=True, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.stdout, sub_docs.template_text(name) + "\n")
        self.assertEqual(sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*")), before)

    # 작업 ID를 주면 구현 문서 구현안마다 번호와 이름, 요구사항, 목표만 출력하고, 다른 템플릿은 거부한다.
    def test_render_approval_from_task_docs(self):
        folder = self.root / ".agent-logs" / "task" / TASK
        for kind in ("research", "refute"):
            (folder / f"{kind}.md").unlink()
        (folder / "status.md").write_text("# 작업\n\n## 원인 분석\n", encoding="utf-8")
        item = ("### 구현안 {n}. {name}\n\n#### 사용자 확인 시각\n\n2026-11-16 10:00:00\n\n#### 문제\n\n문제 원문이다.\n\n"
                "#### 요구사항\n\n요구사항 3. 요청\n\n#### 목표\n\n- 목표 원문이다.\n\n#### 구현 내용\n\n- 변경한다.\n\n#### 기대 결과\n\n- 결과 원문이다.\n  - 하위 결과이다.\n\n"
                "#### 한계\n\n- 없음\n\n#### 잠재 위험\n\n- 위험 원문이다. (출처: https://example.com/a)\n\n"
                "#### 검증\n\n- 검증 원문이다. (정적)\n\n#### Test Case\n\n- 차단 동작: 없음\n\n")
        (folder / "spec.md").write_text("## 구현안 목록\n\n<!-- 주석 -->\n\n" + item.format(n=1, name="첫 요구") + "## 작업 계획\n", encoding="utf-8")
        run = lambda form: subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--print-template", form,
                                           "--task", TASK], cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        out = run("plan-implement").stdout
        self.assertEqual(out.strip(), "\n".join([
            "[plan: implement]", "", "# 구현 승인 요청", "", "## 작업 문서", "", f"- [작업 경과 문서](.agent-logs/task/{TASK}/status.md)",
            f"- [작업 구현 문서](.agent-logs/task/{TASK}/spec.md)", "", "## 구현안 목록", "", "### 구현안 1. 첫 요구", "",
            "- 요구사항: 요구사항 3. 요청", "- 목표: 목표 원문이다."]))
        self.assertNotEqual(run("question-task").returncode, 0)

    # 목록 줄 자리에 배열을 넣으면 줄을 반복하고, 배열이 아니면 그 줄 하나만 쓴다.
    def test_repeat_list_line(self):
        head = ["선택 필요", "로그 모듈 수정", "형식 선택", "https://example.com/a", "구현안 1"]
        two = response_text(self.root, "common-stop", json.dumps(head + [[["A 형식", "모듈 하나 변경"], ["B 형식", "모듈 둘 변경"]]]))
        self.assertIn("1. A 형식: 모듈 하나 변경\n2. B 형식: 모듈 둘 변경", two)
        one = response_text(self.root, "common-stop", json.dumps(head + ["A 형식", "모듈 하나 변경"]))
        self.assertIn("1. A 형식: 모듈 하나 변경", one)
        self.assertNotIn("2. ", one)

    # 내부 비교는 네 안을 보존한다. 조사한 안을 검토할 때 모든 주장 판정과 선택한 안의 지지를 대조한다.
    def test_researched_review(self):
        folder = self.status.parent
        self.status.write_text("- 작업 단계: 계획\n\n## 요구사항 목록\n\n", encoding="utf-8")
        record_requirements(self.status, REQUIREMENTS)
        options = "".join(f"#### 안 {n}. 방법{n}\n" for n in range(1, 5))
        claims = "".join(f"- 주장 {n}: [조사 1. 안 {n}. 방법{n}] 동작 (출처: https://example.com/{n})\n" for n in range(1, 5))
        (folder / "research.md").write_text("## 조사 계획\n### 조사 1. 항목\n## 조사 결과\n### 조사 1. 항목 결과\n"
                                            + options + "#### 주장 목록\n" + claims, encoding="utf-8")
        results = "## 주장 목록\n" + claims + "## 회차 결과\n### 1회차 반증 결과\n"
        results += "".join(f"- 주장 {n}: 지지 | 출처: https://example.com/{n}\n" for n in range(1, 4))
        refute = folder / "refute.md"
        refute.write_text(results, encoding="utf-8")
        option = sub_docs.review_input(sub_docs.strip_comments(sub_docs.template_text("plan-report")))[1][5][0]
        rows = [[str(n), f"방법{n}"] + [sample(p) for p in option[2:]] for n in range(1, 5)]
        def review(count, *extra):
            data = ["항목", "1", "질문", "결과 요약", "비교표", rows[:count], "의견", *extra]
            return response_text(self.root, "plan-report", json.dumps(data))
        with self.assertRaisesRegex(ValueError, "주장 판정"):
            review(2)
        refute.write_text(results + "- 주장 4: 반증 | 출처: https://example.com/4\n", encoding="utf-8")
        report = review(3)
        self.assertEqual(report.count("#### 안 "), 3)
        self.assertEqual(report.count("- 작동 방식:"), 3)
        self.assertEqual(report.count("- 선택 기준:"), 3)
        self.assertNotIn("사후 실측", report)
        self.assertIn("단일 후보 사유", review(1, "추가 근거", "비교 결과"))
        for count in (1, 4):
            with self.assertRaises(ValueError):
                review(count)
        rows.reverse()
        with self.assertRaisesRegex(ValueError, "반증"):
            review(2)


if __name__ == "__main__":
    unittest.main()
