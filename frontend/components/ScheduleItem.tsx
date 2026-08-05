import React, { useState, useEffect } from 'react';
import { Star } from 'lucide-react';

interface Schedule {
  id: string;
  title: string;
  start_time: string; // ISO 8601 형식
  end_time: string;
  rating?: number;
}

export default function ScheduleItem({ 
  schedule, 
  onRate 
}: { 
  schedule: Schedule, 
  onRate: (id: string, rating: number) => void 
}) {
  const [isCompleted, setIsCompleted] = useState(false);
  const [isRatingMode, setIsRatingMode] = useState(false);
  const [hoverStar, setHoverStar] = useState(0);

  // 1. [Tick 엔진] 1분마다 현재 시간과 종료 시간을 비교하여 상태 업데이트
  useEffect(() => {
    const checkStatus = () => {
      const now = new Date();
      const end = new Date(schedule.end_time);
      setIsCompleted(now > end);
    };

    checkStatus();
    const timer = setInterval(checkStatus, 60000); // 1분마다 체크
    return () => clearInterval(timer);
  }, [schedule.end_time]);

  // 2. 완료된(연해진) 블록 클릭 시 동작
  const handleClick = () => {
    if (isCompleted) {
      setIsRatingMode(true);
    }
  };

  return (
    <div 
      onClick={handleClick}
      className={`relative p-4 mb-3 rounded-xl transition-all duration-500 cursor-pointer border
        ${!isCompleted 
          ? 'bg-blue-600 border-blue-500 text-white shadow-lg scale-100' // 진행 중: 진하고 선명함
          : isRatingMode 
            ? 'bg-white border-yellow-400 shadow-md scale-[1.02]' // 별점 입력 중: 강조됨
            : 'bg-gray-100 border-gray-200 opacity-50 grayscale-[0.5]' // 완료됨: 연해지고 흑백 느낌
        }`}
    >
      {!isRatingMode ? (
        // 기본 뷰 (진행 중이거나, 연해진 상태)
        <div className="flex justify-between items-center">
          <div>
            <h3 className={`font-bold ${isCompleted ? 'text-gray-500 line-through' : 'text-white'}`}>
              {schedule.title}
            </h3>
            <p className={`text-xs ${isCompleted ? 'text-gray-400' : 'text-blue-100'}`}>
              {isCompleted ? "종료된 일정" : "진행 중인 일정"}
            </p>
          </div>
          {schedule.rating && <span className="text-yellow-500 font-bold">★ {schedule.rating}</span>}
        </div>
      ) : (
        // [핵심] 인라인 별점 입력 뷰
        <div className="flex flex-col items-center py-2 animate-in fade-in zoom-in duration-300">
          <p className="text-sm font-bold text-gray-700 mb-2">이 시간, 행복하셨나요?</p>
          <div className="flex gap-2">
            {[1, 2, 3, 4, 5].map((num) => (
              <Star
                key={num}
                size={28}
                className={`transition-colors duration-200 ${
                  num <= (hoverStar || schedule.rating || 0) 
                    ? 'fill-yellow-400 text-yellow-400' 
                    : 'text-gray-300'
                }`}
                onMouseEnter={() => setHoverStar(num)}
                onMouseLeave={() => setHoverStar(0)}
                onClick={(e) => {
                  e.stopPropagation(); // 부모 클릭 이벤트 전파 방지
                  onRate(schedule.id, num);
                  setIsRatingMode(false);
                }}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}