"""위키 폴더의 절대경로를 조회하거나 등록한다."""
import argparse
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from sub_repo_paths import paths


# 위키 경로를 확인하고 새 경로를 기록한 임시 파일로 설정을 교체한다.
def main() -> int:
    parser = argparse.ArgumentParser(prog="nestlab wiki path", description=__doc__)
    parser.add_argument("path", nargs="?", metavar="PATH", help="기존 위키 폴더의 절대경로(생략 시 조회)")
    value = parser.parse_args().path
    target = paths.LOCAL_SETTINGS
    try:
        if value is None:
            if not target.is_file():
                print("위키 경로 미등록", file=sys.stderr)
                return 1
            stored = target.read_text(encoding="utf-8").strip()
            if not Path(stored).is_absolute() or "\n" in stored:
                parser.error("위키 설정에 저장한 경로를 확인하십시오.")
            print(stored)
            return 0
        root = Path(value)
        if not root.is_absolute() or not root.is_dir() or "\n" in value or "\r" in value:
            parser.error("존재하는 위키 폴더의 절대경로를 한 줄로 지정하십시오.")
        root = root.resolve(strict=True)
        if root == root.parent:
            parser.error("파일 시스템 루트가 아닌 위키 폴더를 지정하십시오.")
        path = root.as_posix()
        if path != path.strip() or "\n" in path or "\r" in path:
            parser.error("한 줄로 저장할 수 있는 위키 경로를 지정하십시오.")
        if target.is_symlink():
            parser.error("위키 설정이 심볼릭 링크이므로 기존 링크를 보존합니다.")
        with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            temp.write_text(path + "\n", encoding="utf-8")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    except (OSError, UnicodeError) as error:
        print(f"위키 경로 처리 실패: {error}", file=sys.stderr)
        return 1
    print(f"위키 경로: {root}\n위키 설정: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
