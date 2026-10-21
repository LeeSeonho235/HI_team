"""서버 실행: python -m api.serve  (호스트·포트는 API_HOST, API_PORT. 프로세스 하나만: 동시 실행 상한이 메모리 기반이다)."""

import uvicorn

from api.settings import ApiSettings


def main() -> None:
    s = ApiSettings()
    uvicorn.run("api.main:app", host=s.api_host, port=s.api_port, workers=1, access_log=False)


if __name__ == "__main__":
    main()
