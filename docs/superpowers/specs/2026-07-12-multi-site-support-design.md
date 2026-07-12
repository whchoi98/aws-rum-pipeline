# Multi-Site Support — Design Spec

**Date**: 2026-07-12
**Status**: Approved
**Author**: Claude Code + WooHyung Choi

---

## 1. Overview

여러 웹사이트/모바일 앱이 단일 RUM 파이프라인으로 이벤트를 전송하고,
모든 이벤트가 `app_name`으로 귀속되어 저장·쿼리·대시보드에서 사이트별로 구분되도록 한다.

### Goals

- SDK 3종(웹/iOS/Android)에 `appName` 설정 옵션 추가, 모든 이벤트에 스탬핑
- `app_name`을 Glue 파티션 키로 추가하여 사이트별 쿼리가 파티션 프루닝되도록 함
- Grafana 3개 대시보드에 사이트 선택 필터(`$app` 템플릿 변수) 추가
- beacon 인증 버그 수정 (쿼리스트링 apiKey ↔ 헤더 전용 authorizer 불일치)
- 웹 SDK 접속 분석 정확도 개선: device_id 영속화, 세션 타임아웃, 체류시간(`page_leave`)
- CDK constructs 동기화 (Terraform과 1:1 유지)
- 사이트 온보딩 절차 런북화

### Non-Goals

- 기존 `raw/platform=...` 레이아웃 데이터의 마이그레이션 (컷오버 — 새 데이터부터 적용)
- `rum_hourly_metrics` / `rum_daily_summary` 집계 테이블 활용 (채우는 ETL이 없는 빈 테이블)
- geo(지역) 분석 (transform이 IP를 PII로 제거하며, geo 수집은 별도 과제)
- 사이트별 접근 권한 분리 (모든 사이트가 하나의 Grafana 워크스페이스/대시보드 공유)
- OpenReplay 변경 (자체 projectKey 멀티 프로젝트로 이미 지원됨)
- AI 에이전트 시스템 프롬프트의 하드코딩 날짜 수정 (별도 이슈)

---

## 2. Decisions (사용자 확정 사항)

| 결정 항목 | 선택 | 근거 |
|---|---|---|
| 대상 범위 | 웹 + 모바일(iOS/Android) SDK 전부 | 앱 트래픽도 사이트 단위 구분 |
| 사이트 식별 | SDK `appName` 명시 (클라이언트 선언) | 사람이 읽는 이름이 데이터에 직접 남음, API 키 교체와 무관, 업계 표준 패턴 |
| 저장 구조 | `app_name` 파티션 키 + 컷오버 (마이그레이션 없음) | 파티션 프루닝으로 Athena 스캔 비용 절감, 기존 데이터는 대부분 시뮬레이터 트래픽 |
| 대시보드 | 기존 3개 대시보드에 사이트 선택 필터 | 유지보수 단일화, All 옵션으로 합산 뷰 |
| 부가 범위 | context.url 호스트명, beacon 버그, UV 정확도, CDK 동기화 모두 포함 | 사용자 선택 |

---

## 3. Data Model

### 3.1 `app_name` 필드

- 모든 RUM 이벤트에 `app_name: string` 추가 (SDK 3종 공통).
- **형식**: `^[a-z0-9-]{1,64}$` — S3 경로·Hive 파티션 키로 사용되므로 강제.
  - SDK init에서 1차 검증(소문자 변환, 규칙 위반 시 console warn + sanitize).
  - transform Lambda에서 2차 sanitize(신뢰 경계는 서버): 대문자→소문자, 허용 외 문자→`-`,
    64자 초과 절단, 결과가 빈 문자열이면 `unknown`.
- **누락 처리**: `app_name` 없는 이벤트(컷오버 기간의 기존 SDK 배포분)는 transform이
  `app_name='unknown'`을 기본 주입한다. ProcessingFailed로 거부하지 않는다(데이터 유실 방지).
- **저장 위치**: Glue **파티션 키로만** 존재한다 (테이블 컬럼 아님).
  - 파티션 값은 S3 경로(`app_name=shop-web/...`)에 저장되고 Athena가 경로에서 읽는다.
  - Firehose의 스키마 기반 Parquet 변환이 레코드 JSON의 `app_name` 필드를 폐기해도
    값이 경로에 보존되므로 무해하다.

### 3.2 신규 이벤트 타입 `page_leave` (웹 SDK)

| 필드 | 내용 |
|---|---|
| event_type | `navigation` |
| event_name | `page_leave` |
| payload.url | 떠나는 페이지 URL (`location.href`) |
| payload.duration_ms | 페이지 진입~이탈 경과 시간 (ms) |

발행 시점: `pagehide` / `visibilitychange:hidden` / SPA route_change 직전.
전송 경로: `sendBeacon` (beacon 인증 수정이 선행 조건).
중복 방지: 페이지(또는 SPA 라우트)당 1회만 발행하는 가드 플래그.

### 3.3 `context.url` 확장 (웹 SDK)

- 현재: `location.pathname + location.search` (호스트 없음)
- 변경: `location.host + location.pathname + location.search`
- 목적: web-vitals/에러 이벤트의 사이트 귀속을 데이터로 교차 검증 (app_name 설정 오류 탐지)

---

## 4. Components

### 4.1 웹 SDK (`sdk/`)

| 파일 | 변경 |
|---|---|
| `src/config.ts` | `RumConfig.appName: string` (필수), `RumEvent.app_name` 추가 |
| `src/index.ts` | init 시 appName 검증·sanitize, collectorOpts로 전달, device_id/session_id 영속화 로직 |
| `src/collectors/*.ts` | 이벤트 생성 시 `app_name` 스탬핑 (공통 makeEvent 경유) |
| `src/collectors/navigation.ts` | `page_leave` 발행 (pagehide/visibilitychange/route_change) |
| `src/utils/context.ts` | url에 host 포함 |
| `src/utils/id.ts` (또는 신규 `storage.ts`) | localStorage/sessionStorage 영속화 유틸 |
| `src/transport.ts` | 변경 없음 (beacon은 서버측에서 수용) |

**영속화 설계**:
- `device_id`: localStorage 키 `__rum_device_id`. 없으면 생성 후 저장.
  스토리지 불가(프라이빗 모드, 쿼터 초과) 시 인메모리 폴백(현재 동작과 동일).
- `session_id`: sessionStorage 키 `__rum_session` = `{id, lastActivity}`.
  이벤트 발생마다 `lastActivity` 갱신, **30분 비활동** 초과 시 새 세션 ID 발급.

### 4.2 모바일 SDK

- `mobile-sdk-ios`: `Config.swift`에 `appName` 추가, `RumEvent.swift` 직렬화에 `app_name` 포함.
  device_id가 UserDefaults 등에 이미 영속화되어 있는지 확인 후, 미영속이면 동일 적용.
- `mobile-sdk-android`: `Config.kt`에 `appName` 추가, `RumEvent.kt` 직렬화에 포함.
  SharedPreferences 영속화 동일 확인·적용.

### 4.3 beacon 인증 수정

**문제**: `sendBeacon`은 헤더를 설정할 수 없어 SDK가 apiKey를 쿼리스트링(`?apiKey=`)으로
보내지만, authorizer identity source가 `$request.header.x-api-key`뿐이라 beacon 요청은
authorizer 호출 전에 401로 거부된다.

**제약**: HTTP API REQUEST authorizer는 캐싱 활성 시 identity source **전부**가 요청에
있어야 한다. 헤더+쿼리를 한 authorizer에 넣으면 일반 요청(쿼리 없음)이 거부된다.

**해결**: authorizer 리소스를 라우트별로 분리한다.
- `POST /v1/events` → 기존 authorizer (identity source: `$request.header.x-api-key`)
- `POST /v1/events/beacon` → 신규 authorizer (identity source: `$request.querystring.apiKey`)
- Lambda 핸들러(`lambda/authorizer/handler.py`)는 하나를 공유하되 헤더 → 쿼리스트링
  순으로 apiKey를 탐색하도록 수정. SSM 키 목록 검증 로직은 동일.

### 4.4 transform Lambda (`lambda/transform/handler.py`)

- `app_name` sanitize + 기본값(`unknown`) 주입 (REQUIRED_FIELDS에는 추가하지 않음)
- Firehose 동적 파티셔닝 partitionKeys에 `app_name` 추가 (기존: platform/year/month/day/hour)

### 4.5 Terraform

| 모듈 | 변경 |
|---|---|
| `glue-catalog` | `rum_events` 파티션 키를 `[app_name, platform, year, month, day, hour]`로 재정의 (테이블 교체) |
| `firehose` | prefix를 `raw/app_name=!{partitionKeyFromLambda:app_name}/platform=.../...`로 변경 |
| `api-gateway` | beacon 전용 authorizer 리소스 추가, beacon 라우트에 연결 |
| `grafana` | 대시보드 JSON 3종에 `$app` 템플릿 변수 + WHERE 조건 |
| `partition-repair` | 변경 없음 (MSCK REPAIR는 Hive 스타일 경로를 그대로 인식 — 테스트로 확인) |

### 4.6 CDK (`cdk/lib/constructs/`)

glue-catalog, firehose, api-gateway construct에 Terraform과 동일한 변경을 1:1 반영.

### 4.7 Grafana 대시보드

- 3개 대시보드(traffic-overview, web-vitals, error-monitoring)에 `app` 템플릿 변수 추가:
  - 쿼리: `SELECT DISTINCT app_name FROM rum_events` (query 타입, 멀티 선택 + All 허용)
  - 모든 rawSQL에 `AND app_name IN (${app:singlequote})` 조건 추가
- 사이트 필터가 파티션 프루닝되어 워크그룹 100GB 스캔 한도에 유리

### 4.8 AI 에이전트 (`agentcore/agent.py`)

- 코드 변경 없이 신규 데이터 자동 분석 가능
- `SYSTEM_PROMPT`에 app_name 파티션 안내 1~2줄 추가
  (예: "테이블은 app_name 파티션으로 사이트가 구분된다. 사이트별 질의 시 WHERE app_name=... 사용")

### 4.9 Simulator (`simulator/`)

- `appName` 설정 옵션 추가 (환경변수/설정 파일), 2~3개 가상 사이트 트래픽 생성 지원
- E2E 검증의 데이터 소스 역할

---

## 5. Data Flow

```
사이트 A (shop-web)          사이트 B (blog)           모바일 앱 (my-app)
RumSDK.init({appName:       RumSDK.init({appName:     Config(appName:
 'shop-web', apiKey: KA})    'blog', apiKey: KB})      'my-app', apiKey: KC)
      │                          │                         │
      └──────────┬───────────────┴─────────────────────────┘
                 ▼
      POST /v1/events  (x-api-key 헤더)
      POST /v1/events/beacon (?apiKey= 쿼리)  ← page_leave 등 이탈 시점 이벤트
                 │
                 ▼
      Lambda Authorizer (헤더 또는 쿼리에서 키 추출 → SSM 키 목록 대조)
                 │
                 ▼
      ingest Lambda → Firehose → transform Lambda
                                   ├─ app_name sanitize / 기본값 'unknown'
                                   └─ partitionKeys: app_name, platform, year, ...
                 │
                 ▼
      S3  raw/app_name=shop-web/platform=web/year=2026/month=07/...
          raw/app_name=blog/platform=web/...
          raw/app_name=my-app/platform=ios/...
                 │
                 ▼
      Glue rum_events (파티션: app_name/platform/year/month/day/hour)
                 │
                 ├─ Athena: WHERE app_name='shop-web' → 해당 파티션만 스캔
                 ├─ Grafana: $app 템플릿 변수 필터
                 └─ AI 에이전트: app_name 조건 질의
```

---

## 6. Error Handling

| 상황 | 처리 |
|---|---|
| SDK init에 appName 누락/형식 위반 | TS 타입으로 컴파일 타임 강제 + 런타임 sanitize, 빈 값이면 console warn 후 `unknown` |
| 이벤트에 app_name 없음 (구버전 SDK) | transform이 `unknown` 주입 — 거부하지 않음 |
| app_name 형식 위반 (서버 수신) | transform이 sanitize (소문자화, 특수문자→`-`, 64자 절단) |
| localStorage/sessionStorage 접근 불가 | 인메모리 폴백 (현재 동작 유지, UV 정확도만 저하) |
| beacon 요청에 apiKey 쿼리 누락 | 신규 authorizer가 401 (identity source 미충족) — 기존과 동일한 fail-closed |
| MSCK REPAIR가 새 레이아웃 미인식 | 발생 시 partition-repair를 ALTER TABLE ADD PARTITION 방식으로 전환 (컨틴전시) |

---

## 7. Testing

| 대상 | 테스트 |
|---|---|
| 웹 SDK (vitest) | appName 스탬핑(전 collector), sanitize 규칙, device_id 영속화/폴백, 세션 30분 타임아웃, page_leave 발행 시점·중복 가드, context.url 호스트 포함 |
| transform (pytest) | app_name 기본값 주입, sanitize 케이스, partitionKeys에 app_name 포함 |
| authorizer (pytest) | 헤더 경로(기존), 쿼리스트링 경로(신규), 양쪽 모두 없을 때 거부 |
| iOS (swift test) / Android (gradle test) | Config appName, 직렬화에 app_name 포함 |
| simulator (vitest) | appName 옵션 반영 |
| E2E | simulator로 가상 사이트 2~3개 트래픽 생성 → S3 파티션 경로 확인 → Athena `GROUP BY app_name` 검증 → Grafana `$app` 필터 동작 확인 |

---

## 8. Deployment & Cutover

1. **인프라 + Lambda 동시 배포** (terraform apply 1회): Glue 테이블 교체, Firehose prefix,
   transform Lambda, beacon authorizer가 함께 반영된다.
   - **순서 주의**: Firehose prefix가 `partitionKeyFromLambda:app_name`을 참조하는 시점에
     transform이 구버전이면 레코드가 에러 프리픽스로 빠진다. transform Lambda 배포가
     Firehose 설정 변경보다 선행되도록 `depends_on`(또는 2단계 apply)을 명시한다.
     (신버전 transform + 구 prefix 조합은 무해 — 여분의 파티션 키는 무시됨)
2. 배포 직후: 기존 SDK가 보내는 이벤트는 `app_name=unknown` 파티션으로 적재 (유실 없음).
3. **사이트별 SDK 롤아웃**: 각 사이트가 `appName` 포함 스니펫으로 교체하는 즉시 해당
   사이트 파티션으로 적재 시작.
4. 기존 `raw/platform=...` 데이터는 S3에 남지만 새 테이블에서 조회 불가 (컷오버 결정).

### 신규 사이트 온보딩 절차 (런북화)

1. SSM `/{project}/{env}/api-keys`에 사이트 전용 키 추가 (쉼표 구분, `--overwrite`)
2. `allowed_origins`에 사이트 도메인 추가 후 terraform apply (CORS만 갱신, 무중단)
3. 사이트에 SDK 스니펫 배포: `RumSDK.init({ endpoint, apiKey, appName })`
4. Grafana `$app` 드롭다운에 자동 표시 확인 (DISTINCT 쿼리 기반)

---

## 9. Documentation (Auto-Sync 규칙 이행)

- ADR 신규: 멀티사이트 식별자 설계 (app_name 파티션 키 선택 근거) — 기존 최대 번호 +1
- `docs/architecture.md`: Infrastructure 섹션 갱신 (파티션 구조, beacon authorizer)
- `docs/runbooks/`: 사이트 온보딩 런북 신규
- 변경 모듈 CLAUDE.md 갱신: `terraform/modules/glue-catalog`, `firehose`, `api-gateway`,
  `grafana`, `lambda/`, `sdk/`
- `docs/api-reference.md`: beacon 인증 방식 갱신
