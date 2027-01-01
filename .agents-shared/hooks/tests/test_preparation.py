"""편집 요청의 사전 보고와 파일 유형별 스킬 호출 결과를 검증한다."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common")]

from tool_guard import sub_preparation as guard


class PreparationTests(unittest.TestCase):
    # 성공한 호출과 실패한 호출을 구분하고 재시도 후 혼합 편집을 허용한다.
    def test_mixed_edit(self):
        request = dict(role="user", text="수정", calls=[])
        report = dict(role="assistant", phase="commentary", text="두 파일을 수정합니다.", calls=[])
        calls = dict(role="assistant", text="", ids=["a", "b"], calls=[
            ("Skill", {"skill": "nestlab-implement-doc"}),
            ("exec", {"input": 'await tools.exec_command({cmd:"Get-Content skills/nestlab-implement-script/SKILL.md"})'}),
        ])
        result = dict(role="user", text="", calls=[], results=["ok", "error"], outcomes={"a": True, "b": False})
        entries = [request, report, calls, result]
        paths = [Path("a.md"), Path("b.py")]
        with patch.object(guard, "read_session", return_value=entries):
            self.assertEqual(guard.preparation_reason({}, paths), guard.SKILLS + "nestlab-implement-script")
            self.assertIsNone(guard.preparation_reason({}, paths[:1]))
            entries.extend([dict(calls, ids=["c"], calls=calls["calls"][1:]),
                            dict(result, results=["ok"], outcomes={"c": True})])
            self.assertIsNone(guard.preparation_reason({}, paths))
            entries.append(request)
            self.assertIn(guard.REPORT, guard.preparation_reason({}, paths))
            self.assertNotIn(guard.REPORT, guard.preparation_reason({"agent_id": "child"}, paths))
            self.assertIsNone(guard.preparation_reason({}, [Path("image.png")]))
