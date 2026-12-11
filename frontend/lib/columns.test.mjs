// 겹치는 일정 열 배정 검사 — 실행: node --test lib/columns.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { assignColumns } from "./columns.ts";

const cols = (items) => Object.fromEntries(assignColumns(items).map((x) => [x.id, `${x.col}/${x.cols}`]));

test("겹치지 않으면 모두 한 열", () => {
  assert.deepEqual(cols([{ id: "a", start: 9, end: 10 }, { id: "b", start: 10, end: 11 }]), { a: "0/1", b: "0/1" });
});

test("14:00 미팅과 14:00 새 일정은 두 열로 나뉜다", () => {
  assert.deepEqual(cols([{ id: "meet", start: 14, end: 15 }, { id: "new", start: 14, end: 15 }]), { meet: "0/2", new: "1/2" });
});

test("묶음 안에서는 왼쪽부터 빈 열에 넣는다", () => {
  // a 9–11, b 9:30–10, c 10–10:30: c는 b가 끝난 1열에 들어가 묶음은 2열
  assert.deepEqual(
    cols([{ id: "a", start: 9, end: 11 }, { id: "b", start: 9.5, end: 10 }, { id: "c", start: 10, end: 10.5 }]),
    { a: "0/2", b: "1/2", c: "1/2" },
  );
});

test("고스트 블록도 같은 계산에 들어간다", () => {
  assert.deepEqual(
    cols([{ id: "deck", start: 15.5, end: 17 }, { id: "ghost", start: 16, end: 18 }, { id: "run", start: 19, end: 20 }]),
    { deck: "0/2", ghost: "1/2", run: "0/1" },
  );
});
