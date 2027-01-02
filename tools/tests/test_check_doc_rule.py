"""직접 원본 참조 허용과 누락 경로 및 placeholder 구분을 확인한다."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
CLI = TOOLS / "document_validator" / "index.py"
sys.path.insert(0, str(TOOLS))
from document_validator import sub_rules
from document_validator.sub_links import broken_links


class ValidatorTest(unittest.TestCase):
    # 외부 프로젝트에서 통합 검사, 잘못된 입력을 대조한다.
    def test_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = root / "SOUL.md"
            doc.write_text("`missing.md`\n하겠습니다.\n", encoding="utf-8")
            (root / "notes.md").write_text("## 제목\n", encoding="utf-8")
            for options, expected, reference, sentence in (
                ([], 1, True, True),
                (["--target", folder], 1, True, True),
                (["-t", str(doc)], 1, True, True),
                (["-t", "notes.md"], 0, False, False),
                *(([flag], 2, False, False) for flag in ("-i", "--inst", "--instruction", "-s", "--sentence")),
                (["-t", "missing.md"], 2, False, False),
            ):
                with self.subTest(options=options):
                    result = subprocess.run([sys.executable, "-B", str(CLI), *options], cwd=root,
                                            capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertEqual("SOUL.md:1: [검사1" in result.stdout, reference)
                    self.assertEqual("SOUL.md:2: [오류]" in result.stdout, sentence)


class ReferencePathTest(unittest.TestCase):
    # 없는 문서와 없는 절로 연결한 링크는 오류로 표시하고 실제 대상과 웹 주소는 허용한다.
    def test_broken_links(self):
        with tempfile.TemporaryDirectory() as folder:
            doc = Path(folder) / "notes.md"
            for body, expected in (("[문서](missing.md)", ["검사1 경로 없음"]), ("[절](#없는-절)", ["검사2 절 제목 없음"]),
                                   ("[문서](notes.md), [절](notes.md#제목), [웹](https://example.com/a.md)", [])):
                with self.subTest(body=body):
                    doc.write_text(f"## 제목\n\n{body}\n", encoding="utf-8")
                    result = subprocess.run([sys.executable, "-B", str(CLI), "-t", str(doc)], capture_output=True,
                                            text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, int(bool(expected)))
                    self.assertEqual([line.split("[")[1].split("]")[0] for line in result.stdout.splitlines()[:-1]], expected)

    # Markdown에서 유효한 주소와 제목 형식은 허용하고 같은 형식의 끊긴 링크는 표시한다.
    def test_link_forms(self):
        with tempfile.TemporaryDirectory() as folder:
            doc = Path(folder) / "notes.md"
            for name in ("a b.md", "a(1).md", "문서.md"):
                (Path(folder) / name).write_text("# 제목\n", encoding="utf-8")
            heads = "# `코드` 제목\n\n밑줄 제목\n---\n\n<a id=\"anchor\"></a>\n\n"
            for body, expected in (
                ("[문서](a%20b.md)", 0), ("[문서](<a b.md>)", 0), ("[문서](a(1).md)", 0), ("[문서](문서.md '제목')", 0),
                ("[이름]: 문서.md", 0), ("[절](#코드-제목)", 0), ("[절](#밑줄-제목)", 0), ("[절](#anchor)", 0),
                ("<!-- [문서](missing.md) -->", 0), ("[문서](a%20c.md)", 1), ("[문서](missing.md '제목')", 1),
                ("[이름]: missing.md", 1), ("[절](#없는-제목)", 1),
            ):
                with self.subTest(body=body):
                    doc.write_text(heads + body + "\n", encoding="utf-8")
                    self.assertEqual(len(broken_links(doc)), expected)

    # 생성 경로는 검토 대상으로 표시하고 누락된 저장소 파일과 구분한다.
    def test_runtime_paths(self):
        found = sub_rules.check_file("notes.md", {"log-status.md"}, {}, "`status.md`와 `missing.md`")
        self.assertEqual([row[2] for row in found], ["검토", sub_rules.KIND_PATH])

    def test_existing_assets_missing_paths_and_placeholders(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            assets = (".agents-shared/settings/wiki-root", ".agents-shared/templates/workflow/approval.md",
                      ".agents-shared/templates/workflow/approval-plan.md")
            for asset in assets:
                path = root / asset
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# 원본\n", encoding="utf-8")
            source = root / "AGENTS.md"
            source.write_text("## 규칙\n" + "\n".join(f"- `{asset}`" for asset in assets)
                              + "\n- `.agents-shared/missing.md`\n- `<archive_root>/note.md`\n- `~/.codex/config.toml`\n", encoding="utf-8")
            found = sub_rules.check_file("AGENTS.md", {".agents-shared"}, {}, root=root)
            self.assertEqual([(kind, value) for _, _, kind, value in found],
                             [(sub_rules.KIND_PATH, ".agents-shared/missing.md")])


class SkillAgentNameTest(unittest.TestCase):
    # 스킬 본문의 에이전트명은 위반이고, 작업 ID와 경로 안의 일치와 스킬 밖 문서는 위반이 아니다.
    def test_agent_names_only_in_skill_body(self):
        body = ("# 스킬\n- director가 배정한다.\n- Nico에게 묻는다.\n```text\nworker 호출\n```\n"
                "- 작업 20261110-005442-director-misstep-hooks를 읽는다.\n- `.agents-shared/agents/reviewer/AGENTS.md` 참조\n"
                "- 조사 담당이 확인한다.\n")
        found = sub_rules.check_file(".agents-shared/skills/demo/SKILL.md", set(), {}, body)
        self.assertEqual([(line, value) for _, line, kind, value in found if kind == sub_rules.KIND_AGENT],
                         [(2, "director"), (3, "Nico"), (5, "worker")])
        self.assertFalse([v for v in sub_rules.check_file("AGENTS.md", set(), {}, body) if v[2] == sub_rules.KIND_AGENT])


class NegativeTest(unittest.TestCase):
    # 문제 표현을 인용한 두 종류의 예시와 일반 목록을 구분한다.
    def test_example_negative(self):
        body = ("- 규칙\n  - 수정 대상 예시: `A가 아니라 B`,\n    `A이다. B하지 않는다.`\n"
                "    - `C하지 않는다`\n- 이어지는 줄 아님\n")
        for label in ("수정 대상 예시", "문제 대상 예시"):
            with self.subTest(label=label):
                self.assertEqual(sub_rules.check_file("AGENTS.md", set(), {}, body.replace("수정 대상 예시", label)), [])
        other = "  - 예시 목록:\n    `A이다. B하지 않는다.`\n"
        self.assertEqual(sub_rules.check_file("AGENTS.md", set(), {}, other), [])

    # '하지 않는다'는 문장 검사에서 검토 대상으로 구분한다.
    def test_rule_negative(self):
        from document_validator.sub_sentence import check_sentence
        body = "- 결과를 단정하지 않는다.\n"
        self.assertEqual(sub_rules.check_file("AGENTS.md", set(), {}, body), [])
        self.assertIn("검토", [level for _, level, _ in check_sentence(body)])


class RecordIdTest(unittest.TestCase):
    # 주석과 docstring의 식별자는 검사8 위반이고, 문자열 리터럴과 폴더, 작업 색인 일반 언급은 허용한다.
    def test_record_ids_only_in_comments_and_docstrings(self):
        src = ('"""모듈 설명 20261114-170000-workflow-entry-guards 참조."""\n'
               "# 사건 20261114-1700-0a1b2c3d 기록\n"
               "x = 1  # 보강 (요구사항 23)\n"
               "# 문서는 .agent-logs/task/20261114-170000-a/implement.md 를 본다\n"
               "# .agent-logs/ 폴더와 .agent-logs/task/index.md 일반 언급\n"
               "y = '20261114-170000-workflow-entry-guards (요구사항 1)'\n")
        found = sub_rules.check_file("hooks/demo.py", set(), {}, src)
        self.assertEqual([(line, kind) for _, line, kind, _ in found], [(i, "검사8 작업 기록 식별자") for i in (1, 2, 3, 4)])
        self.assertFalse(sub_rules.check_file("hooks/demo.py", set(), {}, "# .agent-logs/ 폴더\nz = '20261114-170000-abc'\n"))


class PreToolUseHook(unittest.TestCase):
    """--hook 입력의 쓰기 뒤 파일 내용을 검사해 위반이면 deny하고 파일은 바꾸지 않는다."""

    # --hook 모드를 실행해 (출력 JSON 또는 None)을 반환한다.
    def run_hook(self, data):
        import json
        out = subprocess.run([sys.executable, "-B", str(CLI), "--hook"], input=json.dumps(data),
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        return json.loads(out) if out.strip() else None

    # Edit의 쓰기 뒤 내용에 부정형 위반이 생기면 deny하고, 위반 없는 Edit과 검사 대상이 아닌 파일은 출력이 없다.
    def test_edit_and_patch(self):
        target = TOOLS.parent / "AGENTS.md"
        before = target.read_bytes()
        title = "# 저장소 공통 지침"
        edit = lambda new: {"tool_name": "Edit", "cwd": str(TOOLS.parent),
                            "tool_input": {"file_path": str(target), "old_string": title, "new_string": new}}
        denied = self.run_hook(edit(title + "\n\n- 이렇게 하지 마십시오."))
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("검사4 부정형", denied["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.run_hook(edit(title + " 개정")))
        other = {"tool_name": "Write", "cwd": str(TOOLS.parent),
                 "tool_input": {"file_path": str(TOOLS.parent / "notes-unrelated.txt"), "content": "하지 마"}}
        self.assertIsNone(self.run_hook(other))
        patch = ("*** Begin Patch\n*** Update File: AGENTS.md\n@@\n-" + title + "\n+" + title + "\n+\n+- 이렇게 하지 마십시오.\n*** End Patch")
        denied = self.run_hook({"tool_name": "apply_patch", "cwd": str(TOOLS.parent), "tool_input": {"input": patch}})
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(target.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
