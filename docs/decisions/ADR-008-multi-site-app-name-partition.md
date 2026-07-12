<p align="center">
  <a href="#-한국어"><kbd>🇰🇷 한국어</kbd></a>&nbsp;&nbsp;&nbsp;
  <a href="#-english"><kbd>🇺🇸 English</kbd></a>
</p>

# 🇰🇷 한국어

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

<p align="right"><a href="#-english">🇺🇸 English ↓</a></p>

# 🇺🇸 English

# ADR-008: Multi-Site Identifier — app_name Partition Key

**Date**: 2026-07-12
**Status**: Accepted

## Context

Multiple sites/apps need to share a single RUM pipeline, but the event schema and Glue table
had no site identifier, making it impossible to distinguish sites in the stored data.
Alternatives considered: (a) SDK explicitly declares `appName`, (b) the ingest Lambda stamps
the authorizer's `apiKeyId`, (c) a hybrid approach.

## Decision

- Add `appName` to the configuration of all 3 SDKs (web/iOS/Android) and stamp every event with `app_name`.
- `app_name` exists **only as a partition key** on the Glue `rum_events` table (not a column).
  Partition order: `app_name, platform, year, month, day, hour`.
- The transform Lambda sanitizes it (`^[a-z0-9-]{1,64}$`) and injects `unknown` when missing.
- Existing `raw/platform=...` data is not migrated (cutover).

## Consequences

- (+) Per-site queries benefit from partition pruning, reducing Athena scan cost inversely with the number of sites
- (+) A human-readable name persists directly in the data, independent of API key rotation
- (+) No conflict with Firehose's schema-based Parquet conversion (the value is preserved in the S3 path)
- (−) Client-declared value, so it can be spoofed (acceptable for internal analytics use)
- (−) Replacing the Glue table means existing data cannot be queried from the new table
- (−) In-flight records may fall into the error prefix when the new partition layout takes effect (recommend halting traffic during deployment)

<p align="right"><a href="#-한국어">🇰🇷 한국어 ↑</a></p>
