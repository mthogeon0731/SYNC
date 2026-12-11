// 넛지 본문 해석 검사 — 실행: node --test lib/nudge.test.mjs (Node 23.6+ 타입 제거로 .ts를 바로 import)
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseNudge } from "./nudge.ts";

test("미팅 준비: 첫 줄은 행동 문장, 👤·🧠·⚡ 줄은 항목, 남은 줄은 문단", () => {
  const v = parseNudge(
    "meeting_prep",
    "10/21에 보내기로 한 자료, 전달 여부부터 확인하세요.\n👤 김대표(X사 대표) · 시리즈A 클로징 직후\n🧠 1차 미팅(10/21) 별점 3/5.\n⚡️ 오늘: 자료 피드백 확답 받기\n이번 미팅 뒤 회고를 한 줄 남기면 다음 브리핑이 달라집니다.",
  );
  assert.equal(v.kind, "미팅 준비");
  assert.equal(v.action, "10/21에 보내기로 한 자료, 전달 여부부터 확인하세요.");
  assert.deepEqual(v.rows, [
    { label: "상대", value: "김대표(X사 대표) · 시리즈A 클로징 직후" },
    { label: "지난 만남", value: "1차 미팅(10/21) 별점 3/5." },
    { label: "오늘 확인", value: "자료 피드백 확답 받기" },
  ]);
  assert.deepEqual(v.rest, ["이번 미팅 뒤 회고를 한 줄 남기면 다음 브리핑이 달라집니다."]);
});

test("미팅 준비: 근거 없는 줄이 빠져도 있는 줄만 항목이 된다", () => {
  const v = parseNudge("meeting_prep", "박심사역과는 첫 만남입니다.\n⚡ 오늘: 최근 집행한 딜을 물어보세요");
  assert.equal(v.action, "박심사역과는 첫 만남입니다.");
  assert.deepEqual(v.rows, [{ label: "오늘 확인", value: "최근 집행한 딜을 물어보세요" }]);
});

test("회복: 고정 문장을 이어진 일정·추가한 블록으로 나눈다", () => {
  const v = parseNudge(
    "recovery",
    "08:30 '팀 데일리 스크럼'부터 '오로라커머스 이도윤 이사 파트너십 미팅'까지 4건이 쉬는 시간 없이 이어졌습니다. 12:00부터 15분을 휴식으로 막아 두었습니다.",
  );
  assert.equal(v.kind, "회복");
  assert.equal(v.action, "4건이 쉬는 시간 없이 이어져서 12:00부터 15분을 휴식으로 막아 두었습니다.");
  assert.deepEqual(v.rows, [
    { label: "이어진 일정", value: "08:30 팀 데일리 스크럼부터 오로라커머스 이도윤 이사 파트너십 미팅까지 4건" },
    { label: "추가한 블록", value: "12:00–12:15 회복 휴식" },
  ]);
  assert.equal(v.restStart, 12);
});

test("형식이 다른 본문은 문단 하나로", () => {
  assert.deepEqual(parseNudge("meeting_prep", "줄 하나\n줄 둘"), { kind: "미팅 준비", action: "줄 하나\n줄 둘", rows: [], rest: [] });
  assert.equal(parseNudge("recovery", "다른 문장").action, "다른 문장");
});
