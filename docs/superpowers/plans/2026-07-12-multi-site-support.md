# Multi-Site Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 여러 사이트/앱의 RUM 이벤트를 단일 파이프라인에서 `app_name`으로 구분하여 수집·저장·대시보드 분석한다.

**Architecture:** SDK 3종(웹/iOS/Android)이 모든 이벤트에 `app_name`을 스탬핑하고, transform Lambda가 sanitize 후 Firehose 동적 파티셔닝 키로 추가한다. `app_name`은 Glue 테이블의 **파티션 키로만** 존재하며(컬럼 아님), S3 경로 `raw/app_name=X/platform=.../`에 값이 보존된다. Grafana 3개 대시보드는 `$app` 템플릿 변수로 필터링한다. 부수 작업: beacon 인증 버그 수정(쿼리스트링 전용 authorizer 추가), 웹 SDK UV 정확도 개선(device_id localStorage 영속화 + 30분 세션 + page_leave 체류시간).

**Tech Stack:** TypeScript(웹 SDK·simulator, vitest) / Python 3.12(Lambda, pytest) / Swift 5.9(iOS) / Kotlin 1.9(Android) / Terraform HCL + CDK TypeScript

**Spec:** `docs/superpowers/specs/2026-07-12-multi-site-support-design.md`

## Global Constraints

- `app_name` 형식: `^[a-z0-9-]{1,64}$` — sanitize 규칙(TS/Python 동일 의미): 소문자화 → `[^a-z0-9-]`를 `-`로 치환 → 64자 절단 → 빈 문자열이면 `unknown`
- `app_name` 누락 이벤트는 transform에서 `unknown` 주입 — 절대 ProcessingFailed로 거부하지 않는다
- Glue 파티션 키 순서는 S3 프리픽스 순서와 일치해야 한다: `app_name, platform, year, month, day, hour`
- `app_name`은 Glue 테이블 **컬럼에 추가하지 않는다** (파티션 키로만 — Parquet 변환이 레코드의 app_name 필드를 폐기해도 경로에 보존됨)
- 웹 SDK: TypeScript strict, ES2017+, Node.js globals 금지, vitest(jsdom)
- Lambda: 각 함수 디렉터리에서 `python3 -m pytest test_handler.py -v`
- Terraform: 커밋 전 `terraform fmt -recursive` 필수
- 커밋 메시지 끝에 다음 트레일러 추가: `Claude-Session: https://claude.ai/code/session_01QgZTWTzwRf8haX6DkoXVBz`
- 각 태스크 완료 시 즉시 커밋 (frequent commits)

---

### Task 1: 웹 SDK — sanitizeAppName 유틸

**Files:**
- Create: `sdk/src/utils/app-name.ts`
- Test: `sdk/tests/utils/app-name.test.ts`

**Interfaces:**
- Produces: `sanitizeAppName(raw: string): string` — 이후 Task 2(init 검증), Task 9(simulator는 자체 값 사용)가 의존

- [ ] **Step 1: 실패하는 테스트 작성**

```typescript
// sdk/tests/utils/app-name.test.ts
import { describe, it, expect } from 'vitest';
import { sanitizeAppName } from '../../src/utils/app-name';

describe('sanitizeAppName', () => {
  it('유효한 이름은 그대로 반환', () => {
    expect(sanitizeAppName('shop-web')).toBe('shop-web');
    expect(sanitizeAppName('blog2')).toBe('blog2');
  });

  it('대문자는 소문자로 변환', () => {
    expect(sanitizeAppName('Shop-Web')).toBe('shop-web');
  });

  it('허용 외 문자는 하이픈으로 치환', () => {
    expect(sanitizeAppName('shop web!')).toBe('shop-web-');
    expect(sanitizeAppName('내사이트')).toBe('----');
  });

  it('64자 초과는 절단', () => {
    expect(sanitizeAppName('a'.repeat(80))).toBe('a'.repeat(64));
  });

  it('빈 문자열은 unknown, 공백은 하이픈 치환', () => {
    expect(sanitizeAppName('')).toBe('unknown');
    expect(sanitizeAppName('   ')).toBe('---');
  });
});
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd sdk && npx vitest run tests/utils/app-name.test.ts`
Expected: FAIL — `Cannot find module '../../src/utils/app-name'`

- [ ] **Step 3: 최소 구현**

```typescript
// sdk/src/utils/app-name.ts
/** app_name sanitize — transform Lambda의 _sanitize_app_name과 동일 의미 유지 */
export function sanitizeAppName(raw: string): string {
  const cleaned = raw.toLowerCase().replace(/[^a-z0-9-]/g, '-').slice(0, 64);
  return cleaned.length === 0 ? 'unknown' : cleaned;
}
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd sdk && npx vitest run tests/utils/app-name.test.ts`
Expected: PASS (5 tests)

- [ ] **Step 5: 커밋**

```bash
git add sdk/src/utils/app-name.ts sdk/tests/utils/app-name.test.ts
git commit -m "feat(sdk): add sanitizeAppName util for multi-site support"
```

---

### Task 2: 웹 SDK — appName 설정·이벤트 스탬핑·context.url 호스트 포함

**Files:**
- Modify: `sdk/src/config.ts`
- Modify: `sdk/src/index.ts`
- Modify: `sdk/src/utils/context.ts`
- Modify: `sdk/src/collectors/navigation.ts`, `sdk/src/collectors/error.ts`, `sdk/src/collectors/resource.ts`, `sdk/src/collectors/web-vitals.ts`
- Modify: `sdk/tests/collectors/navigation.test.ts`, `sdk/tests/utils/context.test.ts`
- Create: `sdk/tests/collectors/app-name-stamping.test.ts`

**Interfaces:**
- Consumes: `sanitizeAppName` (Task 1)
- Produces: `RumConfig.appName: string`(필수), `RumEvent.app_name: string`, 각 collector의 `CollectorOptions.appName: string` — Task 3/4가 이 형태의 `collectorOpts`를 그대로 사용

- [ ] **Step 1: 실패하는 테스트 작성**

```typescript
// sdk/tests/collectors/app-name-stamping.test.ts
import { describe, it, expect, afterEach } from 'vitest';
import { NavigationCollector } from '../../src/collectors/navigation';
import { ErrorCollector } from '../../src/collectors/error';
import type { RumEvent } from '../../src/config';

const OPTS = { sessionId: 's1', deviceId: 'd1', appName: 'shop-web', appVersion: '1.0.0' };

describe('app_name 스탬핑', () => {
  let collector: { destroy(): void } | null = null;
  afterEach(() => { collector?.destroy(); collector = null; });

  it('NavigationCollector 이벤트에 app_name 포함', () => {
    const captured: RumEvent[] = [];
    collector = new NavigationCollector({ ...OPTS, onEvent: (e) => captured.push(e) });
    expect(captured[0].app_name).toBe('shop-web');
  });

  it('ErrorCollector 이벤트에 app_name 포함', () => {
    const captured: RumEvent[] = [];
    collector = new ErrorCollector({ ...OPTS, onEvent: (e) => captured.push(e) });
    window.dispatchEvent(new ErrorEvent('error', { message: 'boom', filename: 'app.js' }));
    expect(captured[0].app_name).toBe('shop-web');
  });
});
```

```typescript
// sdk/tests/utils/context.test.ts — 기존 describe 블록에 테스트 1개 추가
  it('url에 호스트가 포함된다', () => {
    const ctx = getBrowserContext();
    expect(ctx.url).toContain(location.host);
  });
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd sdk && npx vitest run tests/collectors/app-name-stamping.test.ts tests/utils/context.test.ts`
Expected: FAIL — 타입 에러(`appName` 프로퍼티 없음) 또는 `app_name` undefined, url 호스트 미포함

- [ ] **Step 3: 스키마·유틸 구현**

`sdk/src/config.ts` — `RumConfig`에 `appName: string;`을 `apiKey` 다음 줄에 추가, `RumEvent`에 `app_name: string;`을 `device_id` 다음 줄에 추가:

```typescript
export interface RumConfig {
  endpoint: string;
  apiKey: string;
  appName: string;
  appVersion: string;
  sampleRate?: number;
  flushInterval?: number;
  maxBatchSize?: number;
  debug?: boolean;
}

export interface RumEvent {
  session_id: string;
  user_id: string;
  device_id: string;
  app_name: string;
  timestamp: number;
  platform: 'web';
  app_version: string;
  event_type: 'performance' | 'action' | 'error' | 'navigation' | 'resource';
  event_name: string;
  payload: Record<string, unknown>;
  context: {
    url: string;
    device: { os: string; browser: string };
    connection: { type: string; rtt: number };
  };
}
```

`sdk/src/utils/context.ts:9` — 한 줄 변경:

```typescript
    url: location.host + location.pathname + location.search,
```

- [ ] **Step 4: 4개 collector에 appName 추가**

각 collector의 `CollectorOptions` 인터페이스에 `appName: string;`을 `deviceId` 다음 줄에 추가하고, 이벤트 생성부에 `app_name`을 넣는다.

`sdk/src/collectors/navigation.ts` — `makeEvent` 교체:

```typescript
  private makeEvent(name: string, payload: Record<string, unknown>): RumEvent {
    const { sessionId, deviceId, appName, appVersion } = this.opts;
    return {
      session_id: sessionId, user_id: 'anonymous', device_id: deviceId,
      app_name: appName,
      timestamp: Date.now(), platform: 'web', app_version: appVersion,
      event_type: 'navigation', event_name: name, payload,
      context: getBrowserContext(),
    };
  }
```

`sdk/src/collectors/error.ts` — `makeEvent`를 동일 패턴으로 교체 (event_type: 'error' 유지, `app_name: appName` 추가, 구조분해에 `appName` 추가).

`sdk/src/collectors/resource.ts` — `opts.onEvent({...})` 객체 리터럴 내 `device_id: deviceId,` 다음에 `app_name: opts.appName,` 추가, 구조분해 `const { sessionId, deviceId, appVersion } = opts;`를 `const { sessionId, deviceId, appName, appVersion } = opts;`로 변경 후 `app_name: appName,` 사용.

`sdk/src/collectors/web-vitals.ts` — `emit` 내 객체 리터럴에 동일하게 `app_name: appName,` 추가 (구조분해에 `appName` 포함).

- [ ] **Step 5: index.ts 배선**

`sdk/src/index.ts`:
- import 추가: `import { sanitizeAppName } from './utils/app-name';`
- `RumSDKInstance`에 `appName: string;` 필드 추가
- `init` 내 `const transport = ...` 위에 `const appName = sanitizeAppName(config.appName);` 추가. sanitize 결과가 원본과 다르면 `console.warn('[RumSDK] appName sanitized to', appName);`
- `collectorOpts`에 `appName,` 추가
- `_instance = { ... }`에 `appName,` 추가
- `addCustomEvent`의 이벤트 리터럴에 `app_name: _instance.appName,` 추가 (`device_id` 다음)

- [ ] **Step 6: 기존 테스트 픽스처 갱신**

`sdk/tests/collectors/navigation.test.ts:11-14` — 생성자 옵션에 `appName: 'test-app',` 추가:

```typescript
    collector = new NavigationCollector({
      sessionId: 's1', deviceId: 'd1', appName: 'test-app', appVersion: '1.0.0',
      onEvent: (e) => captured.push(e),
    });
```

- [ ] **Step 7: 전체 테스트 + 타입 체크**

Run: `cd sdk && npm test && npx tsc --noEmit`
Expected: PASS (전체), 타입 에러 0

- [ ] **Step 8: 커밋**

```bash
git add sdk/src sdk/tests
git commit -m "feat(sdk): stamp app_name on all events and include host in context.url"
```

---

### Task 3: 웹 SDK — device_id 영속화 + 30분 세션 (UV 정확도)

**Files:**
- Create: `sdk/src/utils/storage.ts`
- Modify: `sdk/src/index.ts`
- Test: `sdk/tests/utils/storage.test.ts`

**Interfaces:**
- Consumes: `generateId()` (`sdk/src/utils/id.ts`)
- Produces: `getOrCreateDeviceId(): string`, `class SessionManager { current(): string }` — Task 4의 index.ts 상태를 공유. `_instance.session: SessionManager` (기존 `sessionId: string` 필드 대체)

**동작 정의 (모호성 제거):**
- device_id: localStorage 키 `__rum_device_id`. 있으면 재사용, 없으면 `generateId()` 후 저장. 스토리지 접근 예외(프라이빗 모드 등) 시 인메모리 생성값 반환.
- 세션: sessionStorage 키 `__rum_session`에 `{"id":"...","last":<epoch ms>}` JSON 저장. `current()` 호출 시 `Date.now() - last > 1_800_000`(30분)이면 새 ID 발급, 아니면 기존 ID 유지. 어느 쪽이든 `last`를 현재 시각으로 갱신 후 저장. 스토리지 불가 시 인메모리 폴백(동일 로직).
- 이벤트마다 `current()`가 호출되도록 init의 onEvent 래퍼에서 `session_id`를 덮어쓴다. collector가 생성 시점에 캡처한 sessionId보다 래퍼 값이 우선.

- [ ] **Step 1: 실패하는 테스트 작성**

```typescript
// sdk/tests/utils/storage.test.ts
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { getOrCreateDeviceId, SessionManager } from '../../src/utils/storage';

describe('getOrCreateDeviceId', () => {
  beforeEach(() => localStorage.clear());

  it('최초 호출 시 생성 후 localStorage에 저장', () => {
    const id = getOrCreateDeviceId();
    expect(id).toBeTruthy();
    expect(localStorage.getItem('__rum_device_id')).toBe(id);
  });

  it('재호출 시 동일 ID 반환', () => {
    const first = getOrCreateDeviceId();
    expect(getOrCreateDeviceId()).toBe(first);
  });
});

describe('SessionManager', () => {
  beforeEach(() => { sessionStorage.clear(); vi.useFakeTimers(); });
  afterEach(() => vi.useRealTimers());

  it('30분 이내 재호출은 동일 세션', () => {
    const mgr = new SessionManager();
    const sid = mgr.current();
    vi.advanceTimersByTime(29 * 60 * 1000);
    expect(mgr.current()).toBe(sid);
  });

  it('30분 초과 비활동 시 새 세션 발급', () => {
    const mgr = new SessionManager();
    const sid = mgr.current();
    vi.advanceTimersByTime(31 * 60 * 1000);
    expect(mgr.current()).not.toBe(sid);
  });

  it('활동이 계속되면 세션이 연장된다', () => {
    const mgr = new SessionManager();
    const sid = mgr.current();
    for (let i = 0; i < 4; i++) {
      vi.advanceTimersByTime(20 * 60 * 1000);
      mgr.current();
    }
    expect(mgr.current()).toBe(sid); // 총 80분 경과했지만 20분 간격 활동으로 유지
  });

  it('sessionStorage에 세션이 영속된다 (새 인스턴스 = 페이지 리로드)', () => {
    const sid = new SessionManager().current();
    expect(new SessionManager().current()).toBe(sid);
  });
});
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd sdk && npx vitest run tests/utils/storage.test.ts`
Expected: FAIL — `Cannot find module '../../src/utils/storage'`

- [ ] **Step 3: 구현**

```typescript
// sdk/src/utils/storage.ts
import { generateId } from './id';

const DEVICE_KEY = '__rum_device_id';
const SESSION_KEY = '__rum_session';
const SESSION_TIMEOUT_MS = 30 * 60 * 1000;

/** localStorage 기반 device_id — 스토리지 불가 시 인메모리 폴백 */
export function getOrCreateDeviceId(): string {
  try {
    const existing = localStorage.getItem(DEVICE_KEY);
    if (existing) return existing;
    const id = generateId();
    localStorage.setItem(DEVICE_KEY, id);
    return id;
  } catch {
    return generateId();
  }
}

interface SessionState {
  id: string;
  last: number;
}

/** sessionStorage 기반 세션 — 30분 비활동 시 새 세션 발급 */
export class SessionManager {
  private fallback: SessionState | null = null;

  current(): string {
    const now = Date.now();
    const state = this.load();
    const next: SessionState =
      state && now - state.last <= SESSION_TIMEOUT_MS
        ? { id: state.id, last: now }
        : { id: generateId(), last: now };
    this.save(next);
    return next.id;
  }

  private load(): SessionState | null {
    try {
      const raw = sessionStorage.getItem(SESSION_KEY);
      return raw ? (JSON.parse(raw) as SessionState) : this.fallback;
    } catch {
      return this.fallback;
    }
  }

  private save(state: SessionState): void {
    this.fallback = state;
    try {
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(state));
    } catch {
      /* 인메모리 폴백만 유지 */
    }
  }
}
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd sdk && npx vitest run tests/utils/storage.test.ts`
Expected: PASS (6 tests)

- [ ] **Step 5: index.ts 배선**

`sdk/src/index.ts`:
- import 추가: `import { getOrCreateDeviceId, SessionManager } from './utils/storage';`
- `RumSDKInstance`의 `sessionId: string;`을 `session: SessionManager;`로 교체
- `init`의 `const sessionId = generateId(); const deviceId = generateId();` 두 줄을 다음으로 교체:

```typescript
    const session = new SessionManager();
    const sessionId = session.current();
    const deviceId = getOrCreateDeviceId();
```

- `collectorOpts`의 `onEvent`를 세션 갱신 래퍼로 교체:

```typescript
    const collectorOpts = {
      sessionId, deviceId, appName, appVersion: config.appVersion,
      onEvent: (e: RumEvent) => buffer.add({ ...e, session_id: session.current() }),
    };
```

- `_instance = { buffer, transport, collectors, session, deviceId, appName, userId: 'anonymous' };`
- `addCustomEvent`의 `session_id: _instance.sessionId`를 `session_id: _instance.session.current()`로 변경
- `generateId` import가 더 이상 쓰이지 않으면 제거

- [ ] **Step 6: 전체 테스트 + 타입 체크**

Run: `cd sdk && npm test && npx tsc --noEmit`
Expected: PASS, 타입 에러 0

- [ ] **Step 7: 커밋**

```bash
git add sdk/src sdk/tests
git commit -m "feat(sdk): persist device_id and add 30-min session timeout for accurate UV"
```

---

### Task 4: 웹 SDK — page_leave 체류시간 + beacon 경로 수정

**Files:**
- Modify: `sdk/src/collectors/navigation.ts`
- Modify: `sdk/src/transport.ts:34`
- Test: `sdk/tests/collectors/navigation.test.ts` (테스트 추가)

**Interfaces:**
- Consumes: Task 2의 `CollectorOptions`(appName 포함), Task 3과 독립
- Produces: `page_leave` 이벤트 (event_type `navigation`, payload `{ url: string, duration_ms: number }`), beacon 전송 URL `${endpoint}/v1/events/beacon?apiKey=` — Task 5/7의 서버측 변경과 짝을 이룸

**동작 정의:**
- NavigationCollector가 페이지(또는 SPA 라우트) 진입 시각을 기록하고, 다음 시점 중 먼저 오는 1회에 `page_leave`를 발행: (a) `visibilitychange`로 hidden 전환, (b) `pagehide`, (c) SPA route 변경 직전.
- 발행 후 `leaveSent` 가드로 중복 방지. route 변경 시 가드/시각/URL 리셋. 탭이 다시 visible이 되면 가드 리셋 + 진입 시각 재설정(재개된 체류 구간 측정).
- index.ts의 기존 `visibilitychange` flushSync 리스너는 collectors 생성 **이후** 등록되므로, NavigationCollector의 리스너가 먼저 실행되어 page_leave가 버퍼에 담긴 뒤 beacon으로 플러시된다 (등록 순서 = 실행 순서). 이 순서를 바꾸지 말 것.

- [ ] **Step 1: 실패하는 테스트 작성**

`sdk/tests/collectors/navigation.test.ts`의 describe 블록에 추가:

```typescript
  it('visibilitychange hidden 시 page_leave 발행 (1회만)', () => {
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
    document.dispatchEvent(new Event('visibilitychange'));
    const leaves = captured.filter((e) => e.event_name === 'page_leave');
    expect(leaves).toHaveLength(1);
    expect(leaves[0].payload).toHaveProperty('duration_ms');
    expect(typeof (leaves[0].payload as { duration_ms: number }).duration_ms).toBe('number');
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
  });

  it('route 변경 직전에 이전 라우트의 page_leave 발행', () => {
    history.pushState({}, '', '/next');
    const names = captured.map((e) => e.event_name);
    expect(names.indexOf('page_leave')).toBeGreaterThan(-1);
    expect(names.indexOf('page_leave')).toBeLessThan(names.lastIndexOf('route_change'));
  });
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd sdk && npx vitest run tests/collectors/navigation.test.ts`
Expected: FAIL — page_leave 이벤트 없음

- [ ] **Step 3: NavigationCollector 구현**

`sdk/src/collectors/navigation.ts` 전체 교체:

```typescript
import type { RumEvent } from '../config';
import { getBrowserContext } from '../utils/context';

interface CollectorOptions {
  sessionId: string;
  deviceId: string;
  appName: string;
  appVersion: string;
  onEvent: (e: RumEvent) => void;
}

export class NavigationCollector {
  private readonly opts: CollectorOptions;
  private readonly onPopState: () => void;
  private readonly onVisibility: () => void;
  private readonly onPageHide: () => void;
  private readonly origPushState: typeof history.pushState;
  private readonly origReplaceState: typeof history.replaceState;

  private pageStart = Date.now();
  private currentUrl = location.href;
  private leaveSent = false;

  constructor(opts: CollectorOptions) {
    this.opts = opts;
    opts.onEvent(this.makeEvent('page_view', { url: location.href, referrer: document.referrer, duration: 0 }));

    this.origPushState = history.pushState.bind(history);
    this.origReplaceState = history.replaceState.bind(history);
    history.pushState = (...args) => {
      this.emitLeave();
      this.origPushState(...args);
      this.onRouteChange();
    };
    history.replaceState = (...args) => {
      this.emitLeave();
      this.origReplaceState(...args);
      this.onRouteChange();
    };
    this.onPopState = () => {
      this.emitLeave();
      this.onRouteChange();
    };
    window.addEventListener('popstate', this.onPopState);

    this.onVisibility = () => {
      if (document.visibilityState === 'hidden') {
        this.emitLeave();
      } else {
        // 탭 복귀 — 새 체류 구간 시작
        this.leaveSent = false;
        this.pageStart = Date.now();
      }
    };
    document.addEventListener('visibilitychange', this.onVisibility);
    this.onPageHide = () => this.emitLeave();
    window.addEventListener('pagehide', this.onPageHide);
  }

  /** 현재 페이지/라우트의 체류시간을 1회 발행 */
  private emitLeave(): void {
    if (this.leaveSent) return;
    this.leaveSent = true;
    this.opts.onEvent(this.makeEvent('page_leave', {
      url: this.currentUrl,
      duration_ms: Date.now() - this.pageStart,
    }));
  }

  private onRouteChange(): void {
    this.pageStart = Date.now();
    this.currentUrl = location.href;
    this.leaveSent = false;
    this.opts.onEvent(this.makeEvent('route_change', { url: location.href, referrer: '', duration: 0 }));
  }

  private makeEvent(name: string, payload: Record<string, unknown>): RumEvent {
    const { sessionId, deviceId, appName, appVersion } = this.opts;
    return {
      session_id: sessionId, user_id: 'anonymous', device_id: deviceId,
      app_name: appName,
      timestamp: Date.now(), platform: 'web', app_version: appVersion,
      event_type: 'navigation', event_name: name, payload,
      context: getBrowserContext(),
    };
  }

  destroy(): void {
    history.pushState = this.origPushState;
    history.replaceState = this.origReplaceState;
    window.removeEventListener('popstate', this.onPopState);
    document.removeEventListener('visibilitychange', this.onVisibility);
    window.removeEventListener('pagehide', this.onPageHide);
  }
}
```

- [ ] **Step 4: beacon 경로 수정**

`sdk/src/transport.ts:34` 한 줄 변경 — beacon 전용 라우트(쿼리스트링 authorizer)로 전송:

```typescript
    return navigator.sendBeacon(`${endpoint}/v1/events/beacon?apiKey=${apiKey}`, blob);
```

- [ ] **Step 5: 전체 테스트 + 타입 체크**

Run: `cd sdk && npm test && npx tsc --noEmit`
Expected: PASS. `sdk/tests/transport.test.ts`가 기존 beacon URL을 단언하고 있으면 `/v1/events/beacon?apiKey=`로 기대값을 갱신한다.

- [ ] **Step 6: 빌드 확인 + 커밋**

Run: `cd sdk && npm run build`
Expected: dist/ 산출물 생성, 에러 0

```bash
git add sdk/src sdk/tests
git commit -m "feat(sdk): add page_leave dwell-time event and route beacon to /v1/events/beacon"
```

---

### Task 5: authorizer Lambda — 쿼리스트링 apiKey 지원

**Files:**
- Modify: `lambda/authorizer/handler.py`
- Test: `lambda/authorizer/test_handler.py`

**Interfaces:**
- Produces: `_extract_api_key(event) -> str` — 헤더 `x-api-key` 우선, 없으면 `queryStringParameters.apiKey`. Task 7의 beacon 전용 authorizer(쿼리스트링 identity source)와 동일 Lambda를 공유.

- [ ] **Step 1: 실패하는 테스트 작성**

`lambda/authorizer/test_handler.py`에 추가 — `_make_event` 헬퍼 아래에 beacon 이벤트 헬퍼, 그리고 새 테스트 클래스:

```python
def _make_beacon_event(api_key=None):
    """Helper: beacon 경로 — apiKey를 쿼리스트링으로 전달하는 authorizer 이벤트."""
    event = _make_event(api_key=None)
    event["routeKey"] = "POST /v1/events/beacon"
    event["requestContext"]["http"]["path"] = "/v1/events/beacon"
    if api_key is not None:
        event["queryStringParameters"] = {"apiKey": api_key}
    return event


class TestQueryStringApiKey:
    @patch("handler.ssm")
    def test_valid_query_key_returns_authorized(self, mock_ssm):
        import handler
        handler._key_cache = {"keys": None, "expires": 0}

        mock_ssm.get_parameter.return_value = {
            "Parameter": {"Value": "rum-dev-abc123"}
        }
        event = _make_beacon_event("rum-dev-abc123")
        result = handler.handler(event, None)

        assert result["isAuthorized"] is True
        assert result["context"]["apiKeyId"] == "rum-dev-abc123"

    @patch("handler.ssm")
    def test_invalid_query_key_returns_unauthorized(self, mock_ssm):
        import handler
        handler._key_cache = {"keys": None, "expires": 0}

        mock_ssm.get_parameter.return_value = {
            "Parameter": {"Value": "rum-dev-abc123"}
        }
        event = _make_beacon_event("wrong-key")
        result = handler.handler(event, None)

        assert result["isAuthorized"] is False

    def test_missing_query_key_returns_unauthorized(self):
        import handler
        handler._key_cache = {"keys": None, "expires": 0}

        event = _make_beacon_event(api_key=None)
        result = handler.handler(event, None)

        assert result["isAuthorized"] is False

    @patch("handler.ssm")
    def test_header_takes_precedence_over_query(self, mock_ssm):
        import handler
        handler._key_cache = {"keys": None, "expires": 0}

        mock_ssm.get_parameter.return_value = {
            "Parameter": {"Value": "header-key"}
        }
        event = _make_event("header-key")
        event["queryStringParameters"] = {"apiKey": "query-key"}
        result = handler.handler(event, None)

        assert result["isAuthorized"] is True
        assert result["context"]["apiKeyId"] == "header-key"
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd lambda/authorizer && python3 -m pytest test_handler.py -v`
Expected: `TestQueryStringApiKey` 4건 중 valid/precedence 2건 FAIL (헤더 없으면 즉시 거부하는 현재 로직)

- [ ] **Step 3: 구현**

`lambda/authorizer/handler.py` — `handler` 함수 상단을 다음으로 교체하고 `_extract_api_key`를 추가:

```python
def _extract_api_key(event):
    """헤더 x-api-key 우선, 없으면 쿼리스트링 apiKey (beacon 경로용)."""
    api_key = event.get("headers", {}).get("x-api-key", "")
    if api_key:
        return api_key
    return (event.get("queryStringParameters") or {}).get("apiKey", "")


def handler(event, context):
    api_key = _extract_api_key(event)

    if not api_key:
        logger.info("Denied: missing api key (header/query)")
        return {"isAuthorized": False}
```

(이하 `_get_valid_keys()` 검증 로직은 기존 그대로.)

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd lambda/authorizer && python3 -m pytest test_handler.py -v`
Expected: PASS (기존 10건 + 신규 4건)

- [ ] **Step 5: 커밋**

```bash
git add lambda/authorizer/handler.py lambda/authorizer/test_handler.py
git commit -m "fix(authorizer): accept apiKey via query string for sendBeacon requests"
```

---

### Task 6: transform Lambda — app_name sanitize·기본값·파티션 키

**Files:**
- Modify: `lambda/transform/handler.py`
- Test: `lambda/transform/test_handler.py`

**Interfaces:**
- Produces: `_sanitize_app_name(value) -> str` (TS `sanitizeAppName`과 동일 의미), 출력 레코드 `metadata.partitionKeys`에 `app_name` 키 추가 (Task 7의 Firehose 프리픽스 `!{partitionKeyFromLambda:app_name}`과 짝)

- [ ] **Step 1: 실패하는 테스트 작성**

`lambda/transform/test_handler.py`에 클래스 추가:

```python
class TestAppName:
    def test_app_name_becomes_partition_key(self):
        from handler import handler

        event_data = {**VALID_EVENT, "app_name": "shop-web"}
        result = handler({"records": [_make_record(event_data)]}, None)
        keys = result["records"][0]["metadata"]["partitionKeys"]
        assert keys["app_name"] == "shop-web"

    def test_missing_app_name_defaults_to_unknown(self):
        from handler import handler

        result = handler({"records": [_make_record(VALID_EVENT)]}, None)
        rec = result["records"][0]
        assert rec["result"] == "Ok"  # 거부하지 않는다
        assert rec["metadata"]["partitionKeys"]["app_name"] == "unknown"

    def test_app_name_is_sanitized(self):
        from handler import handler

        event_data = {**VALID_EVENT, "app_name": "Shop Web!"}
        result = handler({"records": [_make_record(event_data)]}, None)
        keys = result["records"][0]["metadata"]["partitionKeys"]
        assert keys["app_name"] == "shop-web-"

    def test_app_name_truncated_to_64(self):
        from handler import handler

        event_data = {**VALID_EVENT, "app_name": "a" * 80}
        result = handler({"records": [_make_record(event_data)]}, None)
        keys = result["records"][0]["metadata"]["partitionKeys"]
        assert keys["app_name"] == "a" * 64

    def test_non_string_app_name_defaults_to_unknown(self):
        from handler import handler

        event_data = {**VALID_EVENT, "app_name": 123}
        result = handler({"records": [_make_record(event_data)]}, None)
        keys = result["records"][0]["metadata"]["partitionKeys"]
        assert keys["app_name"] == "unknown"
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd lambda/transform && python3 -m pytest test_handler.py -v`
Expected: `TestAppName` 5건 모두 FAIL (KeyError: 'app_name')

- [ ] **Step 3: 구현**

`lambda/transform/handler.py`:

`REQUIRED_FIELDS` 정의 아래에 추가:

```python
import re

APP_NAME_PATTERN = re.compile(r"[^a-z0-9-]")


def _sanitize_app_name(value):
    """app_name sanitize — SDK의 sanitizeAppName과 동일 의미.

    소문자화 → 허용 외 문자 '-' 치환 → 64자 절단 → 빈 값이면 'unknown'.
    문자열이 아니면 'unknown'.
    """
    if not isinstance(value, str):
        return "unknown"
    cleaned = APP_NAME_PATTERN.sub("-", value.lower())[:64]
    return cleaned if cleaned else "unknown"
```

(참고: `import re`는 파일 상단 import 블록에 배치한다.)

`handler` 내부 — PII 제거 블록(`data.pop("ip", None)`) 바로 위에 추가:

```python
            # 멀티사이트: app_name sanitize 및 기본값 주입
            data["app_name"] = _sanitize_app_name(data.get("app_name", ""))
```

`partitionKeys` dict의 첫 항목으로 `app_name` 추가 (Glue 파티션 키 순서와 일치):

```python
                    "metadata": {
                        "partitionKeys": {
                            "app_name": data["app_name"],
                            "platform": data["platform"],
                            "year": dt.strftime("%Y"),
                            "month": dt.strftime("%m"),
                            "day": dt.strftime("%d"),
                            "hour": dt.strftime("%H"),
                        }
                    },
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd lambda/transform && python3 -m pytest test_handler.py -v`
Expected: PASS (기존 8건 + 신규 5건). 기존 테스트는 app_name 없는 VALID_EVENT를 쓰므로 기본값 주입으로 계속 통과해야 한다.

- [ ] **Step 5: transform CLAUDE.md 갱신**

`lambda/transform/CLAUDE.md`의 Rules 섹션(한/영 모두)에서 파티션 키 항목을 갱신:
- `파티션 키: app_name, platform, year, month, day, hour (UTC 기준)` / `Partition keys: app_name, platform, year, month, day, hour (UTC-based)`
- 규칙 추가: `app_name은 sanitize 후 사용하며 누락 시 'unknown' 주입 (거부하지 않음)` / `app_name is sanitized; missing values default to 'unknown' (never rejected)`

- [ ] **Step 6: 커밋**

```bash
git add lambda/transform
git commit -m "feat(transform): sanitize app_name and emit it as Firehose partition key"
```

---

### Task 7: Terraform — Glue 파티션·Firehose 프리픽스·beacon authorizer

**Files:**
- Modify: `terraform/modules/glue-catalog/main.tf:66` (partition_keys 블록)
- Modify: `terraform/modules/firehose/main.tf:129` (prefix)
- Modify: `terraform/modules/api-gateway/main.tf:105-158` (authorizer/라우트)
- Modify: `terraform/modules/glue-catalog/CLAUDE.md`, `terraform/modules/firehose/CLAUDE.md`, `terraform/modules/api-gateway/CLAUDE.md`

**Interfaces:**
- Consumes: transform의 partitionKeys `app_name` (Task 6), authorizer Lambda의 쿼리스트링 지원 (Task 5)
- Produces: Glue 파티션 스킴 `[app_name, platform, year, month, day, hour]`, beacon 라우트용 `aws_apigatewayv2_authorizer.api_key_beacon` — Task 12의 CDK가 미러링

**주의(배포 동작):** Terraform 의존성 그래프상 transform Lambda가 Firehose 스트림보다 먼저 갱신된다(스트림이 Lambda ARN 참조). 다만 apply 중 구버전 transform이 변환해 둔 in-flight 레코드가 새 프리픽스로 배달되면 `app_name` 파티션 키가 없어 에러 프리픽스로 빠질 수 있다(최대 버퍼 간격 ~60초 분량). **apply 전에 simulator 등 트래픽 발생원을 잠시 중지할 것.** Glue 테이블은 파티션 키 변경으로 **교체(destroy/create)**되며, 기존 `raw/platform=...` 데이터는 새 테이블에서 조회 불가(스펙의 컷오버 결정).

- [ ] **Step 1: Glue 파티션 키 추가**

`terraform/modules/glue-catalog/main.tf` — `rum_events` 테이블의 `partition_keys` 블록 맨 앞(66행 `platform` 블록 위)에 추가:

```hcl
  partition_keys {
    name = "app_name"
    type = "string"
  }
```

- [ ] **Step 2: Firehose 프리픽스 변경**

`terraform/modules/firehose/main.tf:129` — `prefix`를 다음으로 교체:

```hcl
    prefix              = "raw/app_name=!{partitionKeyFromLambda:app_name}/platform=!{partitionKeyFromLambda:platform}/year=!{partitionKeyFromLambda:year}/month=!{partitionKeyFromLambda:month}/day=!{partitionKeyFromLambda:day}/hour=!{partitionKeyFromLambda:hour}/"
```

- [ ] **Step 3: beacon 전용 authorizer 추가**

`terraform/modules/api-gateway/main.tf` — 기존 `aws_apigatewayv2_authorizer.api_key` 리소스 아래에 추가:

```hcl
# beacon 전용 authorizer — sendBeacon은 헤더 설정이 불가해 apiKey를 쿼리스트링으로 보냄.
# HTTP API는 캐싱 시 identity source 전부를 요구하므로 헤더/쿼리를 한 authorizer에 합칠 수 없음.
resource "aws_apigatewayv2_authorizer" "api_key_beacon" {
  count = var.enable_auth ? 1 : 0

  api_id                            = aws_apigatewayv2_api.rum.id
  authorizer_type                   = "REQUEST"
  authorizer_uri                    = var.authorizer_invoke_arn
  authorizer_payload_format_version = "2.0"
  enable_simple_responses           = true
  authorizer_result_ttl_in_seconds  = 300
  identity_sources                  = ["$request.querystring.apiKey"]
  name                              = "${var.project_name}-api-key-beacon-authorizer"
}
```

`aws_apigatewayv2_route.post_beacon`의 `authorizer_id`를 beacon 전용으로 변경:

```hcl
resource "aws_apigatewayv2_route" "post_beacon" {
  api_id    = aws_apigatewayv2_api.rum.id
  route_key = "POST /v1/events/beacon"
  target    = "integrations/${aws_apigatewayv2_integration.ingest_lambda.id}"

  authorization_type = var.enable_auth ? "CUSTOM" : "NONE"
  authorizer_id      = var.enable_auth ? aws_apigatewayv2_authorizer.api_key_beacon[0].id : null
}
```

- [ ] **Step 4: fmt·validate**

Run: `cd terraform && terraform fmt -recursive && terraform validate`
Expected: fmt 변경 없음(또는 자동 정리), `Success! The configuration is valid.`

- [ ] **Step 5: 모듈 CLAUDE.md 갱신 (한/영 모두)**

- `terraform/modules/glue-catalog/CLAUDE.md`: 파티션 키 규칙을 `app_name, platform, year, month, day, hour`로 갱신, `rum_events` 설명의 "5개 파티션 키"를 "6개 파티션 키"로 수정
- `terraform/modules/firehose/CLAUDE.md`: 프리픽스 규칙에 `app_name` 첫 번째 파티션 명시
- `terraform/modules/api-gateway/CLAUDE.md`: Key Resources 표에 `aws_apigatewayv2_authorizer` 2종(헤더용/beacon 쿼리스트링용) 반영, Rules에 "beacon 라우트는 쿼리스트링 identity source 사용" 추가

- [ ] **Step 6: 커밋**

```bash
git add terraform
git commit -m "feat(terraform): add app_name partition, beacon query-string authorizer"
```

---

### Task 8: Grafana 대시보드 — $app 템플릿 변수

**Files:**
- Modify: `terraform/modules/grafana/dashboards/traffic-overview.json`
- Modify: `terraform/modules/grafana/dashboards/web-vitals.json`
- Modify: `terraform/modules/grafana/dashboards/error-monitoring.json`

**Interfaces:**
- Consumes: Glue 파티션 `app_name` (Task 7)
- Produces: 각 대시보드 `templating.list`에 `app` 변수, 모든 rawSQL에 `AND app_name IN (${app:singlequote})` 필터

- [ ] **Step 1: 템플릿 변수 추가 (3개 파일 공통)**

각 파일의 `templating.list` 배열에서 기존 `datasource` 항목 **뒤에** 다음 객체를 추가:

```json
{
  "name": "app",
  "type": "query",
  "label": "Site / App",
  "datasource": { "type": "grafana-athena-datasource", "uid": "${datasource}" },
  "query": { "rawSQL": "SELECT DISTINCT app_name FROM rum_pipeline_db.rum_events ORDER BY 1" },
  "refresh": 2,
  "multi": true,
  "includeAll": true,
  "hide": 0
}
```

- [ ] **Step 2: 모든 rawSQL에 app_name 필터 추가**

3개 파일의 **모든** `rawSQL` 문자열에서 파티션 날짜 필터 `AND day = '${__from:date:DD}'` 바로 뒤에 ` AND app_name IN (${app:singlequote})`를 삽입한다.

대상 rawSQL 수: traffic-overview.json 7개(panel id 1~7), web-vitals.json 6개(panel id 1~6), error-monitoring.json 6개(panel id 1~6) — 총 19개.

변경 예시 (traffic-overview.json panel id 1):

```json
"rawSQL": "SELECT COUNT(*) AS total_events FROM rum_pipeline_db.rum_events WHERE year = '${__from:date:YYYY}' AND month = '${__from:date:MM}' AND day = '${__from:date:DD}' AND app_name IN (${app:singlequote})",
```

sed로 일괄 적용 가능:

```bash
cd terraform/modules/grafana/dashboards
sed -i "s/AND day = '\${__from:date:DD}'/AND day = '\${__from:date:DD}' AND app_name IN (\${app:singlequote})/g" traffic-overview.json web-vitals.json error-monitoring.json
```

- [ ] **Step 3: JSON 유효성 + 삽입 개수 검증**

Run: `cd terraform/modules/grafana/dashboards && for f in *.json; do jq empty "$f" && echo "$f OK"; done && grep -c 'app_name IN' traffic-overview.json web-vitals.json error-monitoring.json`
Expected: 3개 파일 모두 `OK`, grep 카운트 `7`, `6`, `6`

- [ ] **Step 4: 커밋**

```bash
git add terraform/modules/grafana/dashboards
git commit -m "feat(grafana): add \$app site filter variable to all dashboards"
```

---

### Task 9: Simulator — 멀티사이트 트래픽 생성

**Files:**
- Modify: `simulator/src/session.ts`
- Modify: `simulator/src/generator.ts`
- Modify: `simulator/src/index.ts`
- Modify: `simulator/CLAUDE.md`
- Test: `simulator/tests/generator.test.ts`

**Interfaces:**
- Produces: `SessionContext.app_name: string`, `RumEvent.app_name: string`, 환경변수 `RUM_APP_NAMES`(쉼표 구분, 기본 `site-a,site-b,site-c`) — E2E 검증(Task 15)의 데이터 소스

- [ ] **Step 1: 실패하는 테스트 작성**

`simulator/tests/generator.test.ts`의 describe 블록에 추가:

```typescript
  it('모든 이벤트에 세션의 app_name이 포함된다', () => {
    const session = generateSession('2.1.0', 'shop-web');
    const events = generateEvents(session, 10, scenarios.normal);
    for (const e of events) {
      expect(e.app_name).toBe('shop-web');
    }
  });

  it('app_name 미지정 시 site-a/b/c 중 하나가 선택된다', () => {
    const session = generateSession();
    expect(['site-a', 'site-b', 'site-c']).toContain(session.app_name);
  });
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd simulator && npm test`
Expected: FAIL — 타입 에러(`app_name` 없음) 또는 undefined

- [ ] **Step 3: 구현**

`simulator/src/session.ts`:
- `SessionContext`에 `app_name: string;`을 `device_id` 다음 줄에 추가
- 상수 추가(파일의 다른 상수들 옆): `const DEFAULT_APP_NAMES = ['site-a', 'site-b', 'site-c'];`
- `generateSession` 시그니처와 각 platform 분기의 반환 객체 수정:

```typescript
export function generateSession(appVersion = '2.1.0', appName?: string): SessionContext {
  const platform = pickPlatform();
  const app = appName ?? pick(DEFAULT_APP_NAMES);
```

세 분기(ios/android/web)의 반환 객체마다 `device_id: randomUUID(),` 다음에 `app_name: app,` 추가.

`simulator/src/generator.ts`:
- `RumEvent` 인터페이스에 `app_name: string;`을 `device_id` 다음 줄에 추가
- `generateEvents`의 반환 객체에 `device_id: session.device_id,` 다음 줄로 `app_name: session.app_name,` 추가

`simulator/src/index.ts`:
- 환경변수 추가(기존 상수들 옆): `const APP_NAMES = (process.env.RUM_APP_NAMES ?? '').split(',').map((s) => s.trim()).filter(Boolean);`
- `runSession`의 `const session = generateSession();`을 다음으로 교체:

```typescript
  const session = generateSession('2.1.0', APP_NAMES.length > 0 ? APP_NAMES[Math.floor(Math.random() * APP_NAMES.length)] : undefined);
```

- 시작 로그에 표시: `console.log(\`[rum-simulator] Apps: \${APP_NAMES.length > 0 ? APP_NAMES.join(',') : 'site-a,site-b,site-c (default)'}\`);`

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd simulator && npm test`
Expected: PASS (기존 3건 + 신규 2건)

- [ ] **Step 5: simulator CLAUDE.md 갱신**

Key Commands의 실행 예시와 Rules(한/영)에 `RUM_APP_NAMES` 환경변수(선택, 쉼표 구분, 기본 site-a,site-b,site-c) 설명 추가.

- [ ] **Step 6: 커밋**

```bash
git add simulator
git commit -m "feat(simulator): generate multi-site traffic with app_name"
```

---

### Task 10: iOS SDK — appName 추가

**Files:**
- Modify: `mobile-sdk-ios/Sources/RumSDK/Config.swift`
- Modify: `mobile-sdk-ios/Sources/RumSDK/Models/RumEvent.swift`
- Modify: `mobile-sdk-ios/Sources/RumSDK/RumSDK.swift`
- Modify: `mobile-sdk-ios/Sources/RumSDK/Collectors/ScreenCollector.swift`, `CrashCollector.swift`, `PerformanceCollector.swift`, `ActionCollector.swift`
- Test: `mobile-sdk-ios/Tests/RumSDKTests/RumEventTests.swift` (신규)

참고: iOS는 device_id를 이미 UserDefaults에 영속화하고 있어(`RumSDK.swift`의 `resolveDeviceId()`) UV 개선 작업이 불필요하다.

**Interfaces:**
- Produces: `RumConfig.appName: String`, `RumEvent.appName: String` (JSON 키 `app_name`) — 웹 SDK(Task 2)와 동일 스키마

- [ ] **Step 1: 실패하는 테스트 작성**

```swift
// mobile-sdk-ios/Tests/RumSDKTests/RumEventTests.swift
import XCTest
@testable import RumSDK

final class RumEventTests: XCTestCase {
    func testAppNameSerializedAsSnakeCase() throws {
        let event = RumEvent(
            sessionId: "s1", userId: "anonymous", deviceId: "d1",
            timestamp: 1_752_300_000_000, appName: "my-app", appVersion: "1.0.0",
            eventType: .navigation, eventName: .screenView,
            context: RumContext(
                device: RumDeviceInfo(os: "iOS 17", browser: "Safari", model: "iPhone 15"),
                connection: RumConnectionInfo(type: "wifi")
            )
        )
        let data = try JSONEncoder().encode(event)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(json["app_name"] as? String, "my-app")
    }
}
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd mobile-sdk-ios && swift test 2>&1 | tail -5`
Expected: 컴파일 실패 — `RumEvent` init에 `appName` 파라미터 없음

- [ ] **Step 3: 모델·설정 구현**

`Config.swift` — `apiKey` 프로퍼티 아래에 추가하고 init 파라미터/할당에도 동일 위치에 추가:

```swift
    /// 사이트/앱 식별자 (예: "shop-web") — 멀티사이트 구분용, ^[a-z0-9-]{1,64}$ 권장
    public let appName: String
```

init 시그니처: `endpoint:apiKey:appName:appVersion:...` 순서. 할당: `self.appName = appName`.

`RumEvent.swift`:
- `deviceId` 프로퍼티 아래에 `public let appName: String` 추가 (문서 주석: `/// 사이트/앱 식별자 (멀티사이트 구분)`)
- `CodingKeys`에 `case appName = "app_name"` 추가 (`deviceId` 케이스 다음)
- `init` 파라미터에 `appName: String`을 `platform` 앞에 추가, `self.appName = appName` 할당

- [ ] **Step 4: RumSDK.swift와 4개 collector 배선**

`RumSDK.swift`:
- `addCustomEvent`의 `RumEvent(...)` 생성에 `appName: config.appName,` 추가 (`timestamp:` 다음 줄)
- `setupCollectors`에 `let app = config.appName` 추가 후 4개 collector 생성자에 `appName: app,` 전달 (`appVersion:` 앞)

4개 collector(`ScreenCollector.swift`, `CrashCollector.swift`, `PerformanceCollector.swift`, `ActionCollector.swift`) 각각에 동일 패턴 적용:
- 저장 프로퍼티 `private let appName: String`을 `appVersion` 옆에 추가
- `init` 파라미터에 `appName: String` 추가 (`appVersion` 앞) + `self.appName = appName`
- 파일 내 모든 `RumEvent(` 생성 호출에 `appName: appName,` 추가 (`timestamp:` 다음, `appVersion:` 앞)

각 collector의 `RumEvent(` 호출 위치는 `grep -n "RumEvent(" mobile-sdk-ios/Sources/RumSDK/Collectors/*.swift`로 확인한다. ScreenCollector의 예시(`buildScreenViewEvent`):

```swift
        return RumEvent(
            sessionId:  sessionId,
            userId:     userId,
            deviceId:   deviceId,
            timestamp:  Int64(Date().timeIntervalSince1970 * 1000),
            appName:    appName,
            appVersion: appVersion,
            eventType:  .navigation,
            eventName:  .screenView,
            payload:    payload,
            context: RumContext(
                screenName: screenName,
                device:     deviceInfo.deviceInfoModel(),
                connection: deviceInfo.connectionInfoModel()
            )
        )
```

- [ ] **Step 5: 빌드·테스트 통과 확인**

Run: `cd mobile-sdk-ios && swift build && swift test`
Expected: 빌드 성공, 전체 테스트 PASS (기존 EventBuffer/Transport 테스트가 RumEvent를 생성한다면 `appName: "test-app",` 추가 필요)

- [ ] **Step 6: 커밋**

```bash
git add mobile-sdk-ios
git commit -m "feat(ios-sdk): add appName config and app_name event field"
```

---

### Task 11: Android SDK — appName 추가

**Files:**
- Modify: `mobile-sdk-android/rum-sdk/src/main/kotlin/com/myorg/rum/Config.kt`
- Modify: `mobile-sdk-android/rum-sdk/src/main/kotlin/com/myorg/rum/models/RumEvent.kt`
- Modify: `mobile-sdk-android/rum-sdk/src/main/kotlin/com/myorg/rum/RumSDK.kt`
- Modify: `mobile-sdk-android/rum-sdk/src/main/kotlin/com/myorg/rum/collectors/ScreenCollector.kt`, `PerformanceCollector.kt`, `CrashCollector.kt`, `ANRCollector.kt`, `ActionCollector.kt`
- Test: `mobile-sdk-android/rum-sdk/src/test/kotlin/com/myorg/rum/RumEventTest.kt` (신규)

참고: Android도 device_id를 이미 SharedPreferences에 영속화하고 있어(`RumSDK.init`) UV 개선 작업이 불필요하다.

**Interfaces:**
- Produces: `Config.appName: String`, `RumEvent.appName: String` (JSON 키 `app_name`) — 웹/iOS와 동일 스키마

- [ ] **Step 1: 실패하는 테스트 작성**

```kotlin
// mobile-sdk-android/rum-sdk/src/test/kotlin/com/myorg/rum/RumEventTest.kt
package com.myorg.rum

import com.myorg.rum.models.RumEvent
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class RumEventTest {
    @Test
    fun `app_name이 JSON에 직렬화된다`() {
        val event = RumEvent(
            sessionId = "s1",
            userId = "anonymous",
            deviceId = "d1",
            appName = "my-app",
            timestamp = 1_752_300_000_000L,
            appVersion = "1.0.0",
            eventType = "navigation",
            eventName = "screen_view"
        )
        val json = event.toJson()
        assertEquals("my-app", json.getString("app_name"))
    }

    @Test
    fun `fromJson이 app_name을 역직렬화하고 누락 시 unknown`() {
        val json = RumEvent(
            sessionId = "s1", userId = "u", deviceId = "d1", appName = "site-b",
            timestamp = 1L, appVersion = "1.0.0", eventType = "action", eventName = "tap"
        ).toJson()
        assertEquals("site-b", RumEvent.fromJson(json).appName)

        json.remove("app_name")
        assertEquals("unknown", RumEvent.fromJson(json).appName)
    }
}
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd mobile-sdk-android && ./gradlew :rum-sdk:test 2>&1 | tail -5`
Expected: 컴파일 실패 — `RumEvent`에 `appName` 파라미터 없음

- [ ] **Step 3: 모델·설정 구현**

`Config.kt` — `apiKey` 다음에 파라미터 추가 + init 블록에 검증 추가:

```kotlin
    val appName: String,
```

(KDoc `@param appName 사이트/앱 식별자 (예: "shop-web") — 멀티사이트 구분용` 추가)

```kotlin
        require(appName.isNotBlank()) { "appName 은 비어 있을 수 없습니다." }
```

`models/RumEvent.kt`:
- `deviceId` 다음에 프로퍼티 추가: `/** 사이트/앱 식별자 (멀티사이트 구분) */` + `val appName: String,`
- `toJson()`에 `put("device_id", deviceId)` 다음 줄로 `put("app_name", appName)` 추가
- `fromJson()`의 생성 인자에 `appName = json.optString("app_name", "unknown"),` 추가 (`deviceId` 다음)

- [ ] **Step 4: RumSDK.kt와 5개 collector 배선**

`RumSDK.kt`:
- `addCustomEvent`의 `RumEvent(...)` 생성에 `appName = cfg.appName,` 추가 (`deviceId` 다음 줄)
- `init` 내 5개 collector 생성자 호출(ScreenCollector, PerformanceCollector, CrashCollector, ANRCollector, ActionCollector)에 `appName = cfg.appName,` 전달 (`appVersion` 앞)

5개 collector 각각에 동일 패턴 적용:
- 생성자 파라미터 `private val appName: String,`을 `appVersion` 앞에 추가
- 파일 내 모든 `RumEvent(` 생성 호출에 `appName = appName,` 추가 (`deviceId` 다음)

위치 확인: `grep -n "RumEvent(" mobile-sdk-android/rum-sdk/src/main/kotlin/com/myorg/rum/collectors/*.kt`. ScreenCollector의 예시(`onActivityResumed`):

```kotlin
        buffer.add(
            RumEvent(
                sessionId = sessionProvider(),
                userId = userProvider(),
                deviceId = deviceId,
                appName = appName,
                timestamp = now,
                appVersion = appVersion,
                eventType = "navigation",
                eventName = eventName,
                payload = payload,
                context = context
            )
        )
```

- [ ] **Step 5: 빌드·테스트 통과 확인**

Run: `cd mobile-sdk-android && ./gradlew :rum-sdk:build :rum-sdk:test`
Expected: 빌드 성공, 전체 테스트 PASS (기존 EventBufferTest/TransportTest가 RumEvent를 생성한다면 `appName = "test-app",` 추가 필요)

- [ ] **Step 6: 커밋**

```bash
git add mobile-sdk-android
git commit -m "feat(android-sdk): add appName config and app_name event field"
```

---

### Task 12: CDK 동기화 (glue-catalog · firehose · api-gateway)

**Files:**
- Modify: `cdk/lib/constructs/glue-catalog.ts:54-60`
- Modify: `cdk/lib/constructs/firehose.ts:78`
- Modify: `cdk/lib/constructs/api-gateway.ts:66-85`

**Interfaces:**
- Consumes: Task 7의 Terraform 변경과 1:1 동일 의미
- Produces: CDK synth 가능한 동일 인프라 정의

- [ ] **Step 1: glue-catalog.ts 파티션 키 추가**

`RumEventsTable`의 `partitionKeys` 배열 맨 앞에 추가:

```typescript
        partitionKeys: [
          { name: 'app_name', type: 'string' },
          { name: 'platform', type: 'string' },
          { name: 'year', type: 'string' },
          { name: 'month', type: 'string' },
          { name: 'day', type: 'string' },
          { name: 'hour', type: 'string' },
        ],
```

- [ ] **Step 2: firehose.ts 프리픽스 변경**

`prefix`를 다음으로 교체:

```typescript
        prefix: 'raw/app_name=!{partitionKeyFromLambda:app_name}/platform=!{partitionKeyFromLambda:platform}/year=!{partitionKeyFromLambda:year}/month=!{partitionKeyFromLambda:month}/day=!{partitionKeyFromLambda:day}/hour=!{partitionKeyFromLambda:hour}/',
```

- [ ] **Step 3: api-gateway.ts beacon 전용 authorizer**

기존 `httpAuthorizer` 블록과 라우트 for 루프를 다음으로 교체 (경로별 authorizer 분리):

```typescript
    // beacon은 sendBeacon 특성상 apiKey를 쿼리스트링으로 보냄 — 경로별 authorizer 분리
    let headerAuthorizer: apigwv2.IHttpRouteAuthorizer | undefined;
    let beaconAuthorizer: apigwv2.IHttpRouteAuthorizer | undefined;
    if (authorizerFunction) {
      headerAuthorizer = new authorizers.HttpLambdaAuthorizer('ApiKeyAuthorizer', authorizerFunction, {
        authorizerName: `${projectName}-api-key-authorizer`,
        responseTypes: [authorizers.HttpLambdaResponseType.SIMPLE],
        identitySource: ['$request.header.x-api-key'],
        resultsCacheTtl: cdk.Duration.seconds(300),
      });
      beaconAuthorizer = new authorizers.HttpLambdaAuthorizer('ApiKeyBeaconAuthorizer', authorizerFunction, {
        authorizerName: `${projectName}-api-key-beacon-authorizer`,
        responseTypes: [authorizers.HttpLambdaResponseType.SIMPLE],
        identitySource: ['$request.querystring.apiKey'],
        resultsCacheTtl: cdk.Duration.seconds(300),
      });
    }

    const lambdaIntegration = new integrations.HttpLambdaIntegration('IngestIntegration', ingestFn);

    httpApi.addRoutes({
      path: '/v1/events',
      methods: [apigwv2.HttpMethod.POST],
      integration: lambdaIntegration,
      authorizer: headerAuthorizer,
    });
    httpApi.addRoutes({
      path: '/v1/events/beacon',
      methods: [apigwv2.HttpMethod.POST],
      integration: lambdaIntegration,
      authorizer: beaconAuthorizer,
    });
```

- [ ] **Step 4: synth 검증**

Run: `cd cdk && npm install --silent && npx cdk synth --quiet > /dev/null && echo SYNTH_OK`
Expected: `SYNTH_OK`

- [ ] **Step 5: 커밋**

```bash
git add cdk/lib/constructs
git commit -m "feat(cdk): sync app_name partition and beacon authorizer with terraform"
```

---

### Task 13: AI 에이전트 — SYSTEM_PROMPT에 app_name 안내

**Files:**
- Modify: `agentcore/agent.py:74-76` (파티션 컬럼 섹션), `agentcore/agent.py:98-108` (Decision Patterns 표)

**Interfaces:**
- Consumes: Glue 파티션 `app_name` (Task 7)

- [ ] **Step 1: 파티션 컬럼 섹션 갱신**

`agentcore/agent.py`의 SYSTEM_PROMPT 내 "파티션 컬럼" 블록을 다음으로 교체:

```python
파티션 컬럼 (비용 절감 위해 반드시 WHERE에 포함):
- app_name: 사이트/앱 식별자 (예: 'shop-web') — 사이트별 분석 시 WHERE app_name = '...' 필수, 전체 사이트 대상이면 생략 가능
- platform: 'web' | 'ios' | 'android'
- year, month, day, hour (모두 string)
```

- [ ] **Step 2: Decision Patterns 표에 행 추가**

`| 플랫폼 비교 | GROUP BY platform |` 행 아래에 추가:

```python
| 사이트 비교 | GROUP BY app_name (파티션 컬럼) |
```

- [ ] **Step 3: 문법 확인 + 커밋**

Run: `python3 -c "import ast; ast.parse(open('agentcore/agent.py').read())" && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

```bash
git add agentcore/agent.py
git commit -m "docs(agent): document app_name partition in system prompt"
```

---

### Task 14: 문서 — ADR·런북·architecture·CLAUDE.md·CHANGELOG

**Files:**
- Create: `docs/decisions/ADR-008-multi-site-app-name-partition.md`
- Create: `docs/runbooks/15-site-onboarding.md`
- Modify: `docs/architecture.md`, `docs/api-reference.md`, `sdk/CLAUDE.md`, `lambda/authorizer/CLAUDE.md`, `README.md`, `CHANGELOG.md`

**Interfaces:**
- Consumes: Task 1~13의 최종 동작

- [ ] **Step 1: ADR-008 작성**

```markdown
# ADR-008: 멀티사이트 식별자 — app_name 파티션 키

**Date**: 2026-07-12
**Status**: Accepted

## Context

여러 사이트/앱이 단일 RUM 파이프라인을 공유해야 하지만, 이벤트 스키마와 Glue 테이블에
사이트 식별자가 없어 저장된 데이터에서 사이트를 구분할 수 없었다.
검토한 대안: (a) SDK가 appName을 명시 선언, (b) ingest Lambda가 authorizer의
apiKeyId를 스탬핑, (c) 하이브리드.

## Decision

- SDK 3종(web/iOS/Android)의 설정에 `appName`을 추가하고 모든 이벤트에 `app_name`으로 스탬핑한다.
- `app_name`은 Glue `rum_events` 테이블의 **파티션 키로만** 존재한다 (컬럼 아님).
  파티션 순서: `app_name, platform, year, month, day, hour`.
- transform Lambda가 sanitize(`^[a-z0-9-]{1,64}$`)하고 누락 시 `unknown`을 주입한다.
- 기존 `raw/platform=...` 데이터는 마이그레이션하지 않는다 (컷오버).

## Consequences

- (+) 사이트별 쿼리가 파티션 프루닝되어 Athena 스캔 비용이 사이트 수에 반비례해 감소
- (+) 사람이 읽는 이름이 데이터에 직접 남고 API 키 회전과 무관
- (+) Firehose의 스키마 기반 Parquet 변환과 충돌 없음 (값이 S3 경로에 보존)
- (−) 클라이언트 선언값이므로 위조 가능 (내부 분석용으로 허용)
- (−) Glue 테이블 교체로 기존 데이터는 새 테이블에서 조회 불가
- (−) 새 파티션 레이아웃 적용 시점에 in-flight 레코드가 에러 프리픽스로 빠질 수 있음 (배포 시 트래픽 중지 권장)
```

- [ ] **Step 2: 사이트 온보딩 런북 작성**

```markdown
# Runbook 15: 신규 사이트 온보딩

**목적**: 새 사이트/앱을 RUM 파이프라인에 연결한다. 인프라 재배포 불필요.

## 사전 조건
- 파이프라인이 멀티사이트 버전으로 배포되어 있을 것 (ADR-008)
- 대상 사이트의 도메인과 app_name(예: `shop-web`, `^[a-z0-9-]{1,64}$`) 결정

## 절차

### 1. 사이트 전용 API 키 발급
기존 키 목록을 확인하고 새 키를 덧붙인다 (쉼표 구분):

    aws ssm get-parameter --name /rum-pipeline/dev/api-keys --with-decryption --query Parameter.Value --output text
    aws ssm put-parameter --name /rum-pipeline/dev/api-keys --type SecureString \
      --value "<기존키들>,<새키>" --overwrite

반영 지연: authorizer 인메모리 캐시 300초 + API GW authorizer 결과 캐시 300초 → 최대 약 10분.
키↔사이트 매핑은 이 런북 하단 표에 기록한다.

### 2. CORS 허용 도메인 추가
`terraform/terraform.tfvars`의 `allowed_origins`에 사이트 도메인을 추가 후 apply
(CORS 설정만 갱신되는 무중단 변경):

    allowed_origins = ["https://existing.com", "https://new-site.com"]
    cd terraform && terraform apply

### 3. SDK 설치 (웹)

    RumSDK.init({
      endpoint: 'https://<api-id>.execute-api.ap-northeast-2.amazonaws.com',
      apiKey: '<새키>',
      appName: 'shop-web',
      appVersion: '1.0.0',
    });

모바일: iOS `RumConfig(endpoint:apiKey:appName:appVersion:)`, Android `Config(endpoint=, apiKey=, appName=, appVersion=)`.

### 4. 검증
- 10분 후 S3 확인: `aws s3 ls s3://rum-pipeline-data-lake-<account-id>/raw/app_name=shop-web/`
- Athena: `SELECT COUNT(*) FROM rum_pipeline_db.rum_events WHERE app_name='shop-web' AND year='...' AND month='...' AND day='...'`
- Grafana 대시보드 상단 `Site / App` 드롭다운에 새 app_name 표시 확인

## 키↔사이트 매핑 대장
| app_name | API 키 (앞 8자) | 도메인 | 발급일 | 담당 |
|---|---|---|---|---|
```

- [ ] **Step 3: 기존 문서 갱신 (한/영 이중 언어 유지)**

- `docs/architecture.md`: S3 파티션 구조 설명을 `raw/app_name=<site>/platform=<p>/year=.../`로 갱신, 인증 섹션에 beacon 라우트 전용 쿼리스트링 authorizer 1줄 추가, ADR-008 링크 추가
- `docs/api-reference.md`: `POST /v1/events/beacon` 인증 방식을 "쿼리스트링 `?apiKey=`(전용 authorizer)"로 갱신, 이벤트 스키마 예시에 `app_name` 필드 추가
- `sdk/CLAUDE.md`: Rules에 "모든 이벤트에 app_name 스탬핑 (init의 appName 필수 옵션)" 추가, device_id/세션 영속화(localStorage/sessionStorage, 30분 타임아웃) 설명 추가
- `lambda/authorizer/CLAUDE.md`: Rules의 "빈 키 또는 누락된 헤더는 즉시 거부"를 "헤더 x-api-key 우선, 없으면 쿼리스트링 apiKey (beacon 경로) — 둘 다 없으면 즉시 거부"로 갱신
- `README.md`: Web/iOS/Android 설치 예시(108-152행 부근)의 init 코드에 `appName` 추가
- `CHANGELOG.md`: `## [Unreleased]`의 `### Added`(없으면 생성)에 항목 추가:
  - `멀티사이트 지원: 모든 SDK에 appName 설정, app_name Glue 파티션, Grafana $app 필터 (ADR-008)`
  - `웹 SDK: device_id 영속화, 30분 세션 타임아웃, page_leave 체류시간 이벤트`
  - `### Fixed`에: `sendBeacon 요청이 401로 거부되던 beacon 인증 버그 (쿼리스트링 전용 authorizer)`

- [ ] **Step 4: 커밋**

```bash
git add docs sdk/CLAUDE.md lambda/authorizer/CLAUDE.md README.md CHANGELOG.md
git commit -m "docs: add ADR-008, site onboarding runbook, multi-site doc updates"
```

---

### Task 15: 배포·E2E 검증 (수동 게이트 — 배포 전 사용자 확인 필수)

**Files:** 없음 (운영 절차)

**Interfaces:**
- Consumes: Task 1~14 전부

**주의:** `terraform apply`는 Glue 테이블을 교체하고 S3 레이아웃을 바꾸는 파괴적 변경이다. **실행 전 반드시 사용자에게 plan 결과를 보여주고 승인받는다.** 자동 실행 금지.

- [ ] **Step 1: 트래픽 중지 + plan 검토**

simulator(EKS CronJob 포함)를 중지한 뒤:

Run: `cd terraform && terraform plan -out=tfplan-multisite`
Expected: glue-catalog 테이블 replace, firehose 스트림 update, api-gateway authorizer 1개 add + beacon 라우트 update, transform Lambda update. **여기서 멈추고 사용자 승인 대기.**

- [ ] **Step 2: 배포 (사용자 승인 후)**

Run: `cd terraform && terraform apply tfplan-multisite`
Expected: Apply complete

- [ ] **Step 3: 멀티사이트 트래픽 생성**

```bash
cd simulator && RUM_API_ENDPOINT=<endpoint> RUM_API_KEY=<key> \
  RUM_APP_NAMES=site-a,site-b,site-c EVENTS_PER_BATCH=50 CONCURRENT_SESSIONS=5 \
  npx tsx src/index.ts
```

Expected: `Done: sent=250 failed=0/5`

- [ ] **Step 4: S3 파티션 확인 (Firehose 버퍼 60초+ 대기)**

Run: `aws s3 ls s3://rum-pipeline-data-lake-<account-id>/raw/`
Expected: `PRE app_name=site-a/`, `PRE app_name=site-b/`, `PRE app_name=site-c/`

- [ ] **Step 5: 파티션 복구 + Athena 검증**

partition-repair Lambda를 수동 invoke(또는 Athena에서 `MSCK REPAIR TABLE rum_pipeline_db.rum_events`) 후:

```sql
SELECT app_name, COUNT(*) AS events, COUNT(DISTINCT session_id) AS sessions
FROM rum_pipeline_db.rum_events
WHERE year = '2026' AND month = '07'
GROUP BY app_name;
```

Expected: site-a/b/c 3행, 각각 0보다 큰 카운트

주의: 기존 raw/platform=... 레거시 오브젝트가 새 테이블 LOCATION(raw/) 안에 남아 있어 MSCK가 실패할 수 있다. MSCK를 수동 1회 실행해 결과를 확인하고, partition-repair Lambda 로그를 2사이클(30분) 관찰해 반복 실패가 없는지 확인한다. MSCK가 레거시 레이아웃 때문에 실패하면 레거시 오브젝트를 테이블 밖 프리픽스(예: raw-legacy/)로 이동한 뒤 재실행한다 (스펙 §6 컨틴전시: ALTER TABLE ADD PARTITION 전환).

- [ ] **Step 6: Grafana + beacon 확인**

- Grafana traffic-overview에서 `Site / App` 드롭다운으로 사이트 전환 시 수치 변화 확인
- beacon 검증: `curl -X POST "https://<api-id>.execute-api.ap-northeast-2.amazonaws.com/v1/events/beacon?apiKey=<key>" -H 'Content-Type: application/json' -d '[]'` → 400 "Empty event list" 응답이면 성공 (인증 통과 후 본문 검증에서 거부된 것). 401이면 beacon 인증이 여전히 깨진 것.

---

## Self-Review Checklist (플랜 작성자용 — 완료됨)

- 스펙 커버리지: 스키마(T1·T2·T6), SDK 3종(T2~T4·T10·T11), beacon 버그(T4·T5·T7·T12), UV 개선(T3, 모바일은 기영속 확인됨), 인프라(T7), 대시보드(T8), 에이전트(T13), simulator E2E(T9·T15), CDK(T12), 문서(T14) — 스펙 Non-Goals(집계 테이블, geo, 기존 데이터 마이그레이션)는 의도적 제외
- 타입 일관성: `sanitizeAppName`/`_sanitize_app_name` 동일 의미, `CollectorOptions.appName` 전 태스크 일치, partitionKeys 순서 = Glue 순서 = 프리픽스 순서
