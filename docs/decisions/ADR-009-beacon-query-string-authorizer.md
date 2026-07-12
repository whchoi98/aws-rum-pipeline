<p align="center">
  <a href="#-한국어"><kbd>🇰🇷 한국어</kbd></a>&nbsp;&nbsp;&nbsp;
  <a href="#-english"><kbd>🇺🇸 English</kbd></a>
</p>

# 🇰🇷 한국어

# ADR-009: Beacon 라우트 쿼리스트링 API 키 인증

## Status

Accepted

## Context

웹 SDK는 페이지 이탈 시점 이벤트(`page_leave` 등)를 `navigator.sendBeacon`으로 전송한다.
sendBeacon은 브라우저 명세상 **커스텀 헤더를 설정할 수 없어** 기존 `x-api-key` 헤더 인증을
사용할 수 없고, 이 때문에 beacon 요청이 전부 401로 거부되어 이탈 시점 데이터가 유실되고 있었다.

HTTP API의 REQUEST authorizer는 캐싱 활성 시 identity source **전부**가 요청에 존재해야
하므로, 하나의 authorizer에 헤더와 쿼리스트링을 함께 등록하면 일반 요청(쿼리 없음)이
authorizer 호출 전에 거부된다.

## Decision

- `POST /v1/events/beacon` 라우트 전용 authorizer(`api_key_beacon`)를 분리하고
  identity source를 `$request.querystring.apiKey`로 지정한다.
- 기존 `POST /v1/events` 라우트는 `x-api-key` 헤더 authorizer를 유지한다.
- 두 라우트는 동일한 authorizer Lambda를 공유하며, 핸들러는 헤더 → 쿼리스트링 순으로
  키를 탐색한다 (`_extract_api_key`).

## Consequences

- (+) sendBeacon 경로가 인증을 통과해 페이지 이탈 데이터(체류시간)가 유실 없이 수집됨
- (+) 일반 라우트의 인증 방식·캐싱 동작에 영향 없음 (라우트별 authorizer 분리)
- (−) **보안 트레이드오프**: beacon 요청의 API 키가 URL 쿼리스트링에 노출됨 —
  API Gateway 액세스 로그, 중간 프록시 로그에 남을 수 있음
- 완화: RUM API 키는 어차피 브라우저에 노출되는 공개 식별자 수준(비밀 아님)이며,
  사이트별 키 분리(런북 15)로 유출 시 해당 사이트 키만 회전하면 됨.
  authorizer/API GW 캐시(각 5분) 때문에 키 회전 반영에 최대 약 10분 소요.
- 후속 과제: SDK의 beacon URL에 apiKey `encodeURIComponent` 적용 (특수문자 키 대비)

<p align="right"><a href="#-english">🇺🇸 English ↓</a></p>

# 🇺🇸 English

# ADR-009: Query-String API-Key Authorizer for the Beacon Route

## Status

Accepted

## Context

The web SDK sends page-exit events (`page_leave`, etc.) via `navigator.sendBeacon`.
Per the browser spec, sendBeacon **cannot set custom headers**, so the existing
`x-api-key` header authentication cannot be used — all beacon requests were rejected
with 401 and page-exit data was silently lost.

HTTP API REQUEST authorizers with caching enabled require **all** identity sources to
be present on every request, so registering both the header and the query string on a
single authorizer would reject normal requests (which carry no query string) before the
authorizer is even invoked.

## Decision

- Add a dedicated authorizer (`api_key_beacon`) for the `POST /v1/events/beacon` route
  with identity source `$request.querystring.apiKey`.
- The existing `POST /v1/events` route keeps the `x-api-key` header authorizer.
- Both routes share the same authorizer Lambda; the handler looks up the key
  header-first, then query string (`_extract_api_key`).

## Consequences

- (+) The sendBeacon path now authenticates, so page-exit data (dwell time) is
  collected without loss
- (+) No impact on the primary route's auth or caching behavior (per-route authorizers)
- (−) **Security trade-off**: the API key appears in the URL query string for beacon
  requests — it may be recorded in API Gateway access logs and intermediary proxy logs
- Mitigation: RUM API keys are browser-exposed public identifiers by nature (not
  secrets), and per-site keys (Runbook 15) limit blast radius to a single site's key
  rotation. Rotation takes up to ~10 minutes due to authorizer/API GW caches (5 min each).
- Follow-up: apply `encodeURIComponent` to the apiKey in the SDK beacon URL
  (defensive handling for keys containing special characters)

<p align="right"><a href="#-한국어">🇰🇷 한국어 ↑</a></p>
