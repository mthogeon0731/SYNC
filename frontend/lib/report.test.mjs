// 행복 리포트 표시 함수 검사 — 실행: node --test lib/report.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { compareLine, factorLabel, parseReport } from "./report.ts";

test("리포트 글을 요약·높았던 순간·에너지가 빠진 순간·다음 주 한 가지로 나눈다", () => {
  const rows = parseReport(
    "오전 일정 10건 평균은 3.9점, 오후 14건은 2.9점이었습니다.\n표본이 적어 경향만 봅니다.\n\n" +
    "• 높았던 순간 — '제품 기획 딥워크'가 5점이었습니다.\n" +
    "• 에너지가 빠진 순간 — 오후 고객사 미팅이 2점이었고, \"피해야겠다\"고 회고하셨습니다.\n" +
    "• 다음 주 한 가지 — 딥워크를 오전에 두세요.",
  );
  assert.deepEqual(rows.map((r) => r.label), ["요약", "높았던 순간", "에너지가 빠진 순간", "다음 주 한 가지"]);
  assert.equal(rows[0].text, "오전 일정 10건 평균은 3.9점, 오후 14건은 2.9점이었습니다. 표본이 적어 경향만 봅니다.");
  assert.equal(rows[2].text, "오후 고객사 미팅이 2점이었고, \"피해야겠다\"고 회고하셨습니다.");
});

test("구간이 없으면 그 글머리는 빠지고, 이어진 줄은 앞 글머리에 붙는다", () => {
  const rows = parseReport("발견 한 줄\n• 높았던 순간 — 첫 문장\n둘째 문장\n• 다음 주 한 가지 — 실행");
  assert.deepEqual(rows, [
    { label: "요약", text: "발견 한 줄" },
    { label: "높았던 순간", text: "첫 문장 둘째 문장" },
    { label: "다음 주 한 가지", text: "실행" },
  ]);
});

test("글머리가 없으면 요약 한 줄에 전체", () => {
  assert.deepEqual(parseReport("한 줄\n두 줄"), [{ label: "요약", text: "한 줄 두 줄" }]);
});

test("행복 요인 영문 약어를 뗀다", () => {
  assert.deepEqual(["성취 (ACH)", "휴식 (REST)", "관계"].map(factorLabel), ["성취", "휴식", "관계"]);
});

test("지난주 비교 문장과 숫자 뒤 조사", () => {
  assert.equal(compareLine(70, 73), "지난주 평균 73보다 3 낮습니다.");
  assert.equal(compareLine(80, 73), "지난주 평균 73보다 7 높습니다.");
  assert.equal(compareLine(73, 73), "지난주 평균 73과 같습니다.");
  assert.equal(compareLine(72, 72), "지난주 평균 72와 같습니다.");
  assert.equal(compareLine(70, 70), "지난주 평균 70과 같습니다.");
});
