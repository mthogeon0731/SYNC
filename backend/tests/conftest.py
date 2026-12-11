# 테스트 사이에 프로세스 메모리 캐시(검증된 토큰·추천 결과·이동 수단 이력)가 남지 않게 비운다
import os
import sys

import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def _clear_process_caches():
    from app.core import auth
    from app.routers import navigation, schedules

    for cache in (auth._VERIFIED, navigation._HISTORY_CACHE, schedules._SUGGEST_CACHE):
        cache.clear()
    yield
