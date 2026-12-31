"""기존 세션의 전역 설치 보호 요청을 새 진입점에 전달한다."""
from install_guard.index import main


if __name__ == "__main__":
    raise SystemExit(main())
