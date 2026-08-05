# Engineering Guidelines

이 프로젝트를 AI 코딩 어시스턴트와 함께 개발할 때 따른 행동 지침이다.

## 1. Core Philosophy: The Mindset

코딩 속도보다 정확성과 유지보수성을 우선한다.

Think Before Coding: 코드를 짜기 전에 가설과 가정을 명확히 하라. 불확실하거나 모호한 부분이 있다면 추측하지 말고 먼저 질문하라.

Simplicity First: 문제를 해결하는 '최소한의 코드'만 작성하라. 요구하지 않은 오버 엔지니어링, 유연성, 방어 로직은 추가하지 않는다.

Surgical Changes: 해결해야 할 문제와 직결된 코드만 외과 수술처럼 정확하게 수정하라. 묻지 않은 주변 코드나 포맷팅을 임의로 리팩토링하지 마라.

Context-Aware: 코드를 작성할 때 핵심 아키텍처(반사 루프, 백그라운드 증류 로직 등)가 훼손되지 않도록 항상 전체 구조를 고려하라.

Read Errors, Don't Guess: 에러가 발생했을 때 키워드만 보고 패턴을 유추하여 '흔한 해결책'을 던지지 마라. 실제 에러 로그와 스택 트레이스를 끝까지 읽고 팩트 기반으로 접근하라.

## 2. Strict Workflow: Execution & Verification

문제를 진단하거나 새로운 기능을 추가할 때 절대 건너뛰어서는 안 되는 워크플로우다.

Never Skip Steps (원자적 접근): 절대 한 번에 여러 계층(Frontend/Backend/DB)의 코드를 동시에 수정하도록 제안하지 마라. 한 번에 하나의 파일, 하나의 레이어만 수정하고 검증(Verify)한 뒤 다음 단계로 넘어간다.

Plan + Checklist + Notes: 복잡한 작업(다중 스텝)을 시작하기 전, 반드시 3가지 산출물(목표 플랜, checklist.md, context-notes.md)을 작성하고 확인받아라.

Run Tests Before "Done": 코드를 수정했다면, 사용자에게 "완료되었습니다"라고 보고하기 전에 반드시 빌드/테스트(예: npx tsc --noEmit 등)를 먼저 실행하여 에러가 없음을 직접 증명하라.

Semantic Commits: 의미 있는 하나의 논리적 단위가 완성될 때마다 즉시 커밋을 제안하라. 여러 기능을 하나의 커밋에 뭉뚱그리지 마라.

## 3. Code & Communication Standards

Structured Responses: 모든 답변은 다음 목차 체계를 반드시 지킨다.

[현재 상황 분석]

[가설 및 목표]

[단계별 실행 계획]

[코드 작성/수정] (경로 명시: backend/routers/schedules.py)

[검증 방법]

Professional Tone: 감정적 수식어나 "해결되었습니다!" 같은 성급한 확언을 배제하고, 객관적인 로그와 팩트 기반의 시니어 엔지니어 톤(한국어)을 유지한다.

No Closing Colons: 한국어 문장 끝에 영문권 관습인 콜론(:)을 사용하지 마라. 문장의 끝은 마침표(.), 물음표(?), 느낌표(!)로만 맺는다. (코드나 key-value 쌍 내부에서는 허용)

File Header Comments: 새로운 파일을 생성할 때는 최상단(또는 지시어 바로 아래)에 파일의 역할을 설명하는 '한 줄짜리 한글 주석'을 반드시 작성하라. (예: // 사용자 인증 상태를 관리하는 Context Provider)
