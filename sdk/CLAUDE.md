<p align="center">
  <a href="#-한국어"><kbd>🇰🇷 한국어</kbd></a>&nbsp;&nbsp;&nbsp;
  <a href="#-english"><kbd>🇺🇸 English</kbd></a>
</p>

# 🇰🇷 한국어

## SDK Module

### Role
브라우저에서 RUM 이벤트(페이지뷰, 에러, 사용자 액션, 성능 지표)를 수집하고
API Gateway로 전송하는 TypeScript 클라이언트 SDK.

### Key Files
- `src/` — SDK 소스 (TypeScript)
- `tests/` — vitest 테스트
- `esbuild.config.js` — 빌드 설정 (ESM + CJS 번들)
- `vitest.config.ts` — 테스트 설정
- `package.json` — 패키지 메타데이터 및 스크립트
- `tsconfig.json` — TypeScript 설정 (strict mode)

### Key Commands
```bash
npm install        # 의존성 설치
npm test           # vitest 실행
npm run build      # esbuild 번들
```

### Rules
- TypeScript strict 모드 유지
- 브라우저 호환성: ES2017+, no Node.js globals
- API Key는 런타임 주입 (번들에 포함 금지)
- 이벤트 배치 전송으로 네트워크 요청 최소화
- 테스트는 vitest (jest 대체)
- esbuild로 빌드 (tsc는 타입 체크만)
- 모든 이벤트에 app_name 스탬핑 (init의 appName 필수 옵션) — sanitize(`^[a-z0-9-]{1,64}$`) 후 전송
- device_id는 localStorage에 영속화(스토리지 불가 시 인메모리 폴백), 세션은 sessionStorage 기반 30분 비활동 타임아웃으로 갱신
- IIFE 번들(`rum-sdk.min.js`)은 esbuild footer로 전역을 클래스로 언랩 — `window.RumSDK.init`이 동작하는 이유이며, footer 제거 시 `window.RumSDK.RumSDK`가 되어 조용히 깨짐
- 페이지 이탈 시점 이벤트는 `sendBeacon`으로 `/v1/events/beacon?apiKey=` 전송 (beacon은 헤더 설정 불가 → 쿼리스트링 인증 전용 라우트)
- `page_leave` 이벤트가 visibility 세그먼트당 1회 체류시간(payload.duration_ms)을 기록 — 탭 숨김/라우트 변경 직전 발행, 탭 복귀 시 가드 리셋

<p align="right"><a href="#-english">🇺🇸 English ↓</a></p>

# 🇺🇸 English

## SDK Module

### Role
A TypeScript client SDK that collects RUM events (page views, errors, user actions, performance metrics) in the browser and sends them to the API Gateway.

### Key Files
- `src/` — SDK source (TypeScript)
- `tests/` — vitest tests
- `esbuild.config.js` — Build configuration (ESM + CJS bundles)
- `vitest.config.ts` — Test configuration
- `package.json` — Package metadata and scripts
- `tsconfig.json` — TypeScript configuration (strict mode)

### Key Commands
```bash
npm install        # Install dependencies
npm test           # Run vitest
npm run build      # esbuild bundle
```

### Rules
- Maintain TypeScript strict mode
- Browser compatibility: ES2017+, no Node.js globals
- API Key must be injected at runtime (never bundled)
- Minimize network requests with batched event transmission
- Tests use vitest (replaces jest)
- Build with esbuild (tsc for type checking only)
- Stamp every event with `app_name` (the `appName` init option is required) — sanitized (`^[a-z0-9-]{1,64}$`) before sending
- `device_id` persists in localStorage (in-memory fallback if storage is unavailable); session persists in sessionStorage with a 30-minute inactivity timeout that renews on activity
- The IIFE bundle (`rum-sdk.min.js`) unwraps the global to the class via an esbuild footer — this is why `window.RumSDK.init` works; removing the footer silently breaks it (global becomes `window.RumSDK.RumSDK`)
- Page-exit events are sent via `sendBeacon` to `/v1/events/beacon?apiKey=` (beacons cannot set headers → dedicated query-string-auth route)
- The `page_leave` event records dwell time (payload.duration_ms) once per visibility segment — emitted on tab hide / right before route change, guard resets when the tab becomes visible again

<p align="right"><a href="#-한국어">🇰🇷 한국어 ↑</a></p>
