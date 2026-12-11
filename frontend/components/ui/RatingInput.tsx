"use client";
// 별점 입력 — 별마다 왼쪽·오른쪽 반쪽을 눌러 0.5점 단위로 고르고, 한 줄 회고와 함께 저장한다

import { useState } from "react";
import { Star } from "lucide-react";
import Button from "@/components/ui/Button";
import { MAX_LEN } from "@/lib/schedule";

interface Props {
  onSave: (rating: number, note: string) => void;
  onCancel: () => void;
  /** 질문을 별 위 줄에 따로 둔다(Calendar 오른쪽 패널처럼 폭이 좁을 때) */
  stacked?: boolean;
}

export default function RatingInput({ onSave, onCancel, stacked = false }: Props) {
  const [value, setValue] = useState(0);
  const [hover, setHover] = useState(0);
  const [note, setNote] = useState("");
  const shown = hover || value;

  return (
    <div>
      {stacked && <div className="text-[15px] text-fg">이 시간, 어떠셨나요?</div>}
      <div className={`flex items-center ${stacked ? "gap-3.5 mt-2.5" : "gap-4"}`}>
        {!stacked && <span className="text-[15px] text-fg">이 시간, 어떠셨나요?</span>}
        <div className="flex gap-1" onMouseLeave={() => setHover(0)}>
          {[1, 2, 3, 4, 5].map((n) => {
            const fill = shown >= n ? "100%" : shown >= n - 0.5 ? "50%" : "0%";
            return (
              <span key={n} className="relative block w-[26px] h-[26px]">
                <Star size={26} strokeWidth={0} fill="currentColor" className="absolute left-0 top-0 text-star-empty" />
                <span className="absolute left-0 top-0 h-full overflow-hidden" style={{ width: fill }}>
                  <Star size={26} strokeWidth={0} fill="currentColor" className="text-star" />
                </span>
                <button
                  type="button"
                  aria-label={`${n - 0.5}점`}
                  onMouseEnter={() => setHover(n - 0.5)}
                  onClick={() => setValue(n - 0.5)}
                  className="absolute left-0 top-0 w-1/2 h-full cursor-pointer"
                />
                <button
                  type="button"
                  aria-label={`${n}점`}
                  onMouseEnter={() => setHover(n)}
                  onClick={() => setValue(n)}
                  className="absolute right-0 top-0 w-1/2 h-full cursor-pointer"
                />
              </span>
            );
          })}
        </div>
        <span className="text-[13px] text-fg-3 tabular-nums">{shown ? `${shown.toFixed(1)}점` : "별을 눌러 고르세요"}</span>
      </div>
      <input
        value={note}
        onChange={(e) => setNote(e.target.value)}
        maxLength={MAX_LEN.ratingNote}
        placeholder="한 줄 회고 (선택)"
        aria-label="한 줄 회고"
        className={`block w-full ${stacked ? "mt-3" : "mt-3.5"} h-10 px-3 bg-raised border border-line-strong rounded-lg text-[14px] text-fg outline-none focus:border-accent-line transition-colors duration-150`}
      />
      <div className="flex gap-2 mt-3">
        <Button variant="primary" disabled={!value} onClick={() => onSave(value, note.trim())} className="h-9 px-[18px]">
          저장
        </Button>
        <Button variant="ghost" onClick={onCancel} className="h-9 px-3.5">
          취소
        </Button>
      </div>
    </div>
  );
}
