"""운영 실행 진입점 — uvicorn 실행 설정(연결 유지·종료 유예·로그)을 저장소에서 관리한다. 실행: python serve.py

개발은 그대로 `uvicorn main:app --reload`를 쓴다.
프로세스 수는 WEB_CONCURRENCY, 프록시 신뢰 범위는 FORWARDED_ALLOW_IPS 환경변수로 정한다(uvicorn이 직접 읽는다).
프로세스를 2개 이상으로 늘리기 전에 REDIS_URL을 먼저 설정한다 — 한도·일일 예산이 프로세스마다 따로 세어진다.
"""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        # Railway 엣지는 쓰지 않는 연결을 60초 동안 열어 둔다. 서버가 먼저(기본 5초) 끊으면
        # 엣지가 다시 쓰려던 연결이 사라져 간헐적인 502가 난다 → 엣지보다 길게 유지한다
        timeout_keep_alive=75,
        # 재배포·재시작 때 진행 중인 요청과 응답 뒤 증류가 끝나기를 기다리는 시간(초).
        # Railway의 RAILWAY_DEPLOYMENT_DRAINING_SECONDS(SIGTERM → SIGKILL 간격, 기본 0)를 이보다 길게 둬야 효과가 있다
        timeout_graceful_shutdown=25,
        # 요청마다 한 줄씩 남는 접근 로그는 끈다(주소·조회 날짜가 남고 CPU를 쓴다).
        # 오류·느린 요청은 RequestDurationMiddleware가 남긴다
        access_log=False,
    )
