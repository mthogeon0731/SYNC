'use client';

import React from 'react';

interface HappinessGaugeProps {
  score: number;
}

export default function HappinessGauge({ score }: HappinessGaugeProps) {
  return (
    <div className="w-full h-full flex flex-col justify-center">
      {/* 점수 표시부 */}
      <div className="flex items-baseline gap-1 mb-3">
        <span className="text-5xl font-black text-[#1D2C5E] tracking-tighter">
          {score > 0 ? score : "0"}
        </span>
        <span className="text-sm font-bold text-[#5A648A]/50">/ 100</span>
      </div>

      {/* Bar 게이지 배경 */}
      <div className="w-full h-4 bg-[#F4F6FA] rounded-full overflow-hidden border border-[#5A648A]/5">
        {/* 실제 게이지 바 */}
        <div 
          className="h-full bg-[#00F5D4] rounded-full transition-all duration-1000 ease-out"
          style={{ 
            width: `${score}%`,
            boxShadow: '0 0 15px rgba(0, 245, 212, 0.3)' 
          }}
        />
      </div>
      
      <div className="mt-2 text-[10px] font-bold text-[#5A648A] uppercase tracking-widest opacity-60">
        Current Condition
      </div>
    </div>
  );
}