<p align="center">
  <a href="#-한국어"><kbd>🇰🇷 한국어</kbd></a>&nbsp;&nbsp;&nbsp;
  <a href="#-english"><kbd>🇺🇸 English</kbd></a>
</p>

# 🇰🇷 한국어

## 런북: 신규 사이트 온보딩

### 개요
새 사이트/앱을 RUM 파이프라인에 연결한다. 인프라 재배포 불필요.

### 사전 조건
- 파이프라인이 멀티사이트 버전으로 배포되어 있을 것 (ADR-008)
- 대상 사이트의 도메인과 app_name(예: `shop-web`, `^[a-z0-9-]{1,64}$`) 결정

### 절차

#### 1. 사이트 전용 API 키 발급
기존 키 목록을 확인하고 새 키를 덧붙인다 (쉼표 구분):

```bash
aws ssm get-parameter --name /rum-pipeline/dev/api-keys --with-decryption --query Parameter.Value --output text
aws ssm put-parameter --name /rum-pipeline/dev/api-keys --type SecureString \
  --value "<기존키들>,<새키>" --overwrite
```

반영 지연: authorizer 인메모리 캐시 300초 + API GW authorizer 결과 캐시 300초 → 최대 약 10분.
키↔사이트 매핑은 이 런북 하단 표에 기록한다.

#### 2. CORS 허용 도메인 추가
`terraform/terraform.tfvars`의 `allowed_origins`에 사이트 도메인을 추가 후 apply
(CORS 설정만 갱신되는 무중단 변경):

```bash
allowed_origins = ["https://existing.com", "https://new-site.com"]
cd terraform && terraform apply
```

#### 3. SDK 설치 (웹)

```javascript
RumSDK.init({
  endpoint: 'https://<api-id>.execute-api.ap-northeast-2.amazonaws.com',
  apiKey: '<새키>',
  appName: 'shop-web',
  appVersion: '1.0.0',
});
```

모바일: iOS `RumConfig(endpoint:apiKey:appName:appVersion:)`, Android `Config(endpoint=, apiKey=, appName=, appVersion=)`.

#### 4. 검증
- 10분 후 S3 확인: `aws s3 ls s3://rum-pipeline-data-lake-<account-id>/raw/app_name=shop-web/`
- Athena: `SELECT COUNT(*) FROM rum_pipeline_db.rum_events WHERE app_name='shop-web' AND year='...' AND month='...' AND day='...'`
- Grafana 대시보드 상단 `Site / App` 드롭다운에 새 app_name 표시 확인
- 참고: 배포 직후 데이터가 없거나 파티션 미등록 상태에서는 Grafana의 Site / App 드롭다운이 비어 패널이 일시적으로 SQL 오류를 표시할 수 있다 — 첫 데이터 적재 + 파티션 등록 후 해소된다.

### 키↔사이트 매핑 대장
| app_name | API 키 (앞 8자) | 도메인 | 발급일 | 담당 |
|---|---|---|---|---|
| llm-monitor | llm-moni | https://llm-monitor.whchoi.net | 2026-07-12 | whchoi |
| nfm-dashboard | nfm-dash | https://dv4r4bnlhlpcx.cloudfront.net | 2026-07-13 | whchoi |

<p align="right"><a href="#-english">🇺🇸 English ↓</a></p>

# 🇺🇸 English

## Runbook: New Site Onboarding

### Overview
Connect a new site/app to the RUM pipeline. No infrastructure redeployment required.

### Prerequisites
- The pipeline must be deployed on the multi-site version (ADR-008)
- Decide the target site's domain and app_name (e.g., `shop-web`, `^[a-z0-9-]{1,64}$`)

### Procedure

#### 1. Issue a site-specific API key
Check the existing key list and append a new key (comma-separated):

```bash
aws ssm get-parameter --name /rum-pipeline/dev/api-keys --with-decryption --query Parameter.Value --output text
aws ssm put-parameter --name /rum-pipeline/dev/api-keys --type SecureString \
  --value "<existing-keys>,<new-key>" --overwrite
```

Propagation delay: authorizer in-memory cache 300s + API GW authorizer result cache 300s → up to ~10 minutes.
Record the key↔site mapping in the table at the bottom of this runbook.

#### 2. Add the CORS allowed domain
Add the site domain to `allowed_origins` in `terraform/terraform.tfvars`, then apply
(a zero-downtime change that only updates CORS configuration):

```bash
allowed_origins = ["https://existing.com", "https://new-site.com"]
cd terraform && terraform apply
```

#### 3. Install the SDK (Web)

```javascript
RumSDK.init({
  endpoint: 'https://<api-id>.execute-api.ap-northeast-2.amazonaws.com',
  apiKey: '<new-key>',
  appName: 'shop-web',
  appVersion: '1.0.0',
});
```

Mobile: iOS `RumConfig(endpoint:apiKey:appName:appVersion:)`, Android `Config(endpoint=, apiKey=, appName=, appVersion=)`.

#### 4. Verification
- Check S3 after 10 minutes: `aws s3 ls s3://rum-pipeline-data-lake-<account-id>/raw/app_name=shop-web/`
- Athena: `SELECT COUNT(*) FROM rum_pipeline_db.rum_events WHERE app_name='shop-web' AND year='...' AND month='...' AND day='...'`
- Confirm the new app_name appears in the `Site / App` dropdown at the top of the Grafana dashboard
- Note: right after deployment, before any data lands and partitions are registered, the Grafana Site / App dropdown may be empty and panels may briefly show SQL errors — this resolves after the first data arrives and partitions are registered.

### Key↔Site Mapping Ledger
| app_name | API Key (first 8 chars) | Domain | Issued | Owner |
|---|---|---|---|---|
| llm-monitor | llm-moni | https://llm-monitor.whchoi.net | 2026-07-12 | whchoi |
| nfm-dashboard | nfm-dash | https://dv4r4bnlhlpcx.cloudfront.net | 2026-07-13 | whchoi |

<p align="right"><a href="#-한국어">🇰🇷 한국어 ↑</a></p>
