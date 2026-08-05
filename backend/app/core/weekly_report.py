"""주간 행복 보고서 생성 및 데이터 리셋 엔진."""
from __future__ import annotations

import logging

from openai import AsyncOpenAI
from supabase import AsyncClient

from app.services.ai import generate_weekly_summary

logger = logging.getLogger(__name__)

async def generate_weekly_happiness_report(
    user_id: str, 
    supabase: AsyncClient, 
    openai: AsyncOpenAI
) -> None:
    """일주일 치 Raw Log를 분석하여 보고서를 생성하고 로그를 리셋합니다."""
    
    # 1. 일주일 치 누적 Raw Data 조회
    query = supabase.table("happiness_reports").select("id, raw_data_log")
    query = query.eq("user_id", user_id)
    res = await query.execute()
    
    if not res.data:
        logger.info("리포트 레코드가 존재하지 않습니다. | user_id=%s", user_id)
        return
        
    raw_logs = res.data[0].get("raw_data_log")
    if not raw_logs:
        logger.info("분석할 주간 데이터가 없습니다. | user_id=%s", user_id)
        return
        
    report_id = res.data[0]["id"]
    
    # 2. AI 엔진 호출 (프롬프트는 ai.py 내부에서 자동 적용됨)
    weekly_summary_text = await generate_weekly_summary(
        openai=openai,
        user_raw_data=raw_logs
    )
    
    # 3. DB 업데이트: 주간 리포트 JSONB 저장 및 Raw Data 초기화
    update_query = supabase.table("happiness_reports").update({
        "weekly_summary": {"content": weekly_summary_text},
        "raw_data_log": "",
        "last_updated_at": "now()"
    })
    update_query = update_query.eq("id", report_id)
    await update_query.execute()

    logger.info("주간 보고서 생성 및 로그 리셋 완료 | user_id=%s", user_id)