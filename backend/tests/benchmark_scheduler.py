import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
import uuid
from datetime import date, timedelta

from supabase import acreate_client
from app.core.scheduler import run_daily_job_all_users
from app.core.config import get_settings

async def setup_test_data(supabase, user_count=100):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    test_users = [str(uuid.uuid4()) for _ in range(user_count)]
    
    dummy_schedules = []
    for uid in test_users:
        dummy_schedules.append({
            "user_id": uid,
            "title": "테스트 러닝",
            "date": yesterday,
            "hour": 9.0,               
            "duration": 1.0,           
            "time_str": "09:00",       # 🌟 DB 스키마에 맞게 'time_str'로 수정
            "rating": 5.0,
            "physical_status": "10KM_RUN",
            "achievement": "H",
            "expense_context": "INVEST"
        })
    
    await supabase.table("schedules").insert(dummy_schedules).execute()
    return test_users

async def run_benchmark():
    cfg = get_settings()
    supabase = await acreate_client(cfg.supabase_url, cfg.supabase_key)
    
    print("🧪 성능 테스트 시작: 가상 유저 100명 데이터베이스에 생성 중...")
    await setup_test_data(supabase, 100)
    
    print("🚀 배치 프로세스 가동 (Semaphore=10 병렬 처리)...")
    start_time = time.perf_counter()
    
    await run_daily_job_all_users(supabase)
    
    end_time = time.perf_counter()
    total_duration = end_time - start_time
    
    print(f"\n📊 [벤치마크 결과]")
    print(f"- 총 처리 유저: 100명")
    print(f"- 총 소요 시간: {total_duration:.2f}초")
    print(f"- 인당 평균 처리 속도: {total_duration/100:.4f}초")

if __name__ == "__main__":
    asyncio.run(run_benchmark())