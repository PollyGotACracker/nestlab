"""소유자를 붙인 저장소 이름의 인식 범위를 검증한다."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))

from repositories import mentions


class RepositoryNameTests(unittest.TestCase):
    # 설정한 소유자의 이름만 인식하는지 확인한다.
    def test_owner_prefix(self) -> None:
        for text in ("nestlab 봐줘", "me/nestlab 봐줘", "https://github.com/me/nestlab.git"):
            self.assertTrue(mentions(text, "nestlab", "me"), text)
        for text in ("some/nestlab", "https://github.com/acme/nestlab", "co-me/nestlab"):
            self.assertFalse(mentions(text, "nestlab", "me"), text)


if __name__ == "__main__":
    unittest.main()
