#!/usr/bin/env python3
"""Deploy llm-monitor.whchoi.net 전용 RUM 대시보드 — deploy-unified-dashboard.py 스타일.

사용법:
  export GRAFANA_URL=https://<workspace-id>.grafana-workspace.ap-northeast-2.amazonaws.com
  export TOKEN=<service-account-token>
  python3 scripts/deploy-llm-monitor-dashboard.py
"""
import json, urllib.request, os

GRAFANA_URL = os.environ.get("GRAFANA_URL", "https://g-c8cc9b0a52.grafana-workspace.ap-northeast-2.amazonaws.com")
TOKEN = os.environ["TOKEN"]
DB = "rum_pipeline_db"
TBL = f"{DB}.rum_events"
APP = "llm-monitor"

# KST 기준 날짜 (Athena current_date는 UTC — 한국 시간 오전 9시 전 날짜 불일치 방지)
KST_TODAY = "date(current_timestamp AT TIME ZONE 'Asia/Seoul')"
KST_YESTERDAY = f"date_add('day', -1, {KST_TODAY})"

AF = f"app_name = '{APP}'"

# 날짜 필터 (오늘 + 어제, KST) — app_name 파티션 프루닝 포함
DF = (
    f"{AF} AND year = CAST(year({KST_TODAY}) AS VARCHAR) "
    f"AND month = LPAD(CAST(month({KST_TODAY}) AS VARCHAR), 2, '0') "
    f"AND day IN (LPAD(CAST(day({KST_TODAY}) AS VARCHAR), 2, '0'), "
    f"LPAD(CAST(day({KST_YESTERDAY}) AS VARCHAR), 2, '0'))"
)
PF = DF + " AND ('${page}' = 'all' OR json_extract_scalar(context, '$.url') LIKE '%' || '${page}' || '%')"

# 오늘만 (KST)
TDF = (
    f"{AF} AND year = CAST(year({KST_TODAY}) AS VARCHAR) "
    f"AND month = LPAD(CAST(month({KST_TODAY}) AS VARCHAR), 2, '0') "
    f"AND day = LPAD(CAST(day({KST_TODAY}) AS VARCHAR), 2, '0')"
)
TPF = TDF + " AND ('${page}' = 'all' OR json_extract_scalar(context, '$.url') LIKE '%' || '${page}' || '%')"

# 어제만 (KST) — 월 경계 안전 (year/month도 어제 기준으로 산출)
YDF = (
    f"{AF} AND year = CAST(year({KST_YESTERDAY}) AS VARCHAR) "
    f"AND month = LPAD(CAST(month({KST_YESTERDAY}) AS VARCHAR), 2, '0') "
    f"AND day = LPAD(CAST(day({KST_YESTERDAY}) AS VARCHAR), 2, '0')"
)

DWELL = "CAST(json_extract_scalar(payload, '$.duration_ms') AS DOUBLE)"

# ─── 색상 팔레트 ───
C = {
    "purple": "#8B5CF6", "blue": "#3B82F6", "cyan": "#06B6D4",
    "green": "#10B981", "yellow": "#F59E0B", "orange": "#F97316",
    "red": "#EF4444", "pink": "#EC4899", "indigo": "#6366F1",
    "teal": "#14B8A6", "slate": "#64748B",
}


# 데이터소스 UID 하드코딩 — datasource 템플릿 변수는 current 미선택 시
# 모든 패널이 해결 불가로 실패(0 표시)하므로 unified 대시보드와 동일하게 고정.
DS_UID = os.environ.get("DS_UID", "efhx8g5mrvuo0d")


def ds():
    return {"type": "grafana-athena-datasource", "uid": DS_UID}


def tgt(sql, ref="A"):
    return {
        "datasource": ds(),
        "connectionArgs": {"catalog": "AwsDataCatalog", "database": DB, "region": "ap-northeast-2", "resultReuseEnabled": False},
        "format": 1, "rawSQL": sql, "refId": ref,
    }


def p(pid, title, ptype, x, y, w, h, sql, **kw):
    r = {
        "id": pid, "title": title, "type": ptype,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "datasource": ds(),
        "targets": [tgt(s, chr(65 + i)) for i, s in enumerate(sql)] if isinstance(sql, list) else [tgt(sql)],
    }
    for k in ("description", "fieldConfig", "options", "transparent"):
        if k in kw:
            r[k] = kw[k]
    return r


def row(pid, title, y, collapsed=False):
    return {"id": pid, "type": "row", "title": title, "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}, "collapsed": collapsed, "panels": []}


def stat(pid, title, x, y, w, h, sql, color, unit=None, decimals=None):
    fc = {"defaults": {"color": {"mode": "fixed", "fixedColor": color}, "noValue": "0"}}
    if unit:
        fc["defaults"]["unit"] = unit
    if decimals is not None:
        fc["defaults"]["decimals"] = decimals
    return p(pid, title, "stat", x, y, w, h, sql,
             fieldConfig=fc,
             options={"colorMode": "background_solid", "textMode": "value_and_name", "graphMode": "none",
                      "reduceOptions": {"calcs": ["lastNotNull"]}})


def stat_thresh(pid, title, x, y, w, h, sql, steps, unit=None, decimals=None):
    fc = {"defaults": {"color": {"mode": "thresholds"}, "thresholds": {"mode": "absolute", "steps": steps}, "noValue": "0"}}
    if unit:
        fc["defaults"]["unit"] = unit
    if decimals is not None:
        fc["defaults"]["decimals"] = decimals
    return p(pid, title, "stat", x, y, w, h, sql,
             fieldConfig=fc,
             options={"colorMode": "background_solid", "textMode": "value_and_name", "graphMode": "area",
                      "reduceOptions": {"calcs": ["lastNotNull"]}})


def gauge(pid, title, x, y, w, h, sql, steps, unit="ms", vmin=0, vmax=8000, desc="", decimals=None):
    fc = {"defaults": {"unit": unit, "min": vmin, "max": vmax, "color": {"mode": "thresholds"},
                       "thresholds": {"mode": "absolute", "steps": steps}}}
    if decimals is not None:
        fc["defaults"]["decimals"] = decimals
    return p(pid, title, "gauge", x, y, w, h, sql, fieldConfig=fc, description=desc)


# ──────────────────────────────────────────────────────────────
panels = []

# ━━━ SECTION 1: 핵심 KPI ━━━
panels.append(row(100, "📊 핵심 KPI", 0))
panels.append(stat(1, "세션", 0, 1, 3, 3,
    f"SELECT COUNT(DISTINCT session_id) AS v FROM {TBL} WHERE {TPF}", C["purple"]))
panels.append(stat(2, "순 방문자 (UV)", 3, 1, 3, 3,
    f"SELECT COUNT(DISTINCT device_id) AS v FROM {TBL} WHERE {TPF}", C["indigo"]))
panels.append(stat(3, "페이지뷰", 6, 1, 3, 3,
    f"SELECT COUNT(*) AS v FROM {TBL} WHERE event_name='page_view' AND {TPF}", C["blue"]))
panels.append(stat(4, "평균 체류시간", 9, 1, 3, 3,
    f"SELECT ROUND(AVG({DWELL})/1000.0, 1) AS v FROM {TBL} WHERE event_name='page_leave' AND {TPF}",
    C["cyan"], unit="s", decimals=1))
panels.append(stat_thresh(5, "에러", 12, 1, 3, 3,
    f"SELECT COUNT(*) AS v FROM {TBL} WHERE event_type='error' AND {TPF}",
    [{"value": None, "color": C["green"]}, {"value": 10, "color": C["yellow"]}, {"value": 50, "color": C["red"]}]))
panels.append(stat_thresh(6, "에러율 (%)", 15, 1, 3, 3,
    f"SELECT ROUND(CAST(SUM(CASE WHEN event_type='error' THEN 1 ELSE 0 END) AS DOUBLE)*100.0/NULLIF(COUNT(*),0),2) AS v FROM {TBL} WHERE {TPF}",
    [{"value": None, "color": C["green"]}, {"value": 1, "color": C["yellow"]}, {"value": 5, "color": C["red"]}], unit="percent"))
panels.append(stat(7, "액션", 18, 1, 3, 3,
    f"SELECT COUNT(*) AS v FROM {TBL} WHERE event_type='action' AND {TPF}", C["pink"]))
panels.append(stat(8, "리소스 요청", 21, 1, 3, 3,
    f"SELECT COUNT(*) AS v FROM {TBL} WHERE event_type='resource' AND {TPF}", C["teal"]))

# ━━━ SECTION 2: 트래픽 추이 ━━━
panels.append(row(200, "📈 트래픽 추이", 4))
sql_hourly_events = (
    f"SELECT hour AS h, "
    f"SUM(CASE WHEN event_type='performance' THEN 1 ELSE 0 END) AS performance, "
    f"SUM(CASE WHEN event_type='action' THEN 1 ELSE 0 END) AS action, "
    f"SUM(CASE WHEN event_type='error' THEN 1 ELSE 0 END) AS error, "
    f"SUM(CASE WHEN event_type='resource' THEN 1 ELSE 0 END) AS resource, "
    f"SUM(CASE WHEN event_type='navigation' THEN 1 ELSE 0 END) AS navigation "
    f"FROM {TBL} WHERE {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(10, "시간별 이벤트 추이 (유형별)", "barchart", 0, 5, 16, 7, sql_hourly_events,
    fieldConfig={"defaults": {"color": {"mode": "fixed"}},
        "overrides": [
            {"matcher": {"id": "byName", "options": "performance"}, "properties": [{"id": "color", "value": {"fixedColor": C["blue"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "action"}, "properties": [{"id": "color", "value": {"fixedColor": C["cyan"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "error"}, "properties": [{"id": "color", "value": {"fixedColor": C["red"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "resource"}, "properties": [{"id": "color", "value": {"fixedColor": C["teal"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "navigation"}, "properties": [{"id": "color", "value": {"fixedColor": C["purple"], "mode": "fixed"}}]},
        ]},
    options={"stacking": {"mode": "normal"}, "barWidth": 0.7, "legend": {"displayMode": "list", "placement": "bottom"}}))
sql_hourly_users = (
    f"SELECT hour AS h, COUNT(DISTINCT session_id) AS sessions, COUNT(DISTINCT device_id) AS visitors "
    f"FROM {TBL} WHERE {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(11, "시간별 세션 & 방문자", "barchart", 16, 5, 8, 7, sql_hourly_users,
    fieldConfig={"defaults": {"color": {"mode": "fixed"}},
        "overrides": [
            {"matcher": {"id": "byName", "options": "sessions"}, "properties": [{"id": "color", "value": {"fixedColor": C["purple"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "visitors"}, "properties": [{"id": "color", "value": {"fixedColor": C["indigo"], "mode": "fixed"}}]},
        ]},
    options={"barWidth": 0.6, "legend": {"displayMode": "list", "placement": "bottom"}}))

# ━━━ SECTION 3: Core Web Vitals ━━━
panels.append(row(300, "⚡ Core Web Vitals", 12))
panels.append(gauge(20, "LCP (최대 콘텐츠 페인트)", 0, 13, 8, 5,
    f"SELECT ROUND(approx_percentile(CAST(json_extract_scalar(payload, '$.value') AS DOUBLE), 0.75)) AS v FROM {TBL} WHERE event_name='lcp' AND {PF}",
    [{"value": None, "color": C["green"]}, {"value": 2500, "color": C["yellow"]}, {"value": 4000, "color": C["red"]}],
    desc="양호 < 2.5초 | 개선필요 < 4초 | 불량 > 4초"))
panels.append(gauge(21, "CLS (누적 레이아웃 시프트)", 8, 13, 8, 5,
    f"SELECT ROUND(approx_percentile(CAST(json_extract_scalar(payload, '$.value') AS DOUBLE), 0.75), 3) AS v FROM {TBL} WHERE event_name='cls' AND {PF}",
    [{"value": None, "color": C["green"]}, {"value": 0.1, "color": C["yellow"]}, {"value": 0.25, "color": C["red"]}],
    unit="", vmin=0, vmax=1, desc="양호 < 0.1 | 개선필요 < 0.25 | 불량 > 0.25", decimals=3))
panels.append(gauge(22, "INP (다음 페인트 상호작용)", 16, 13, 8, 5,
    f"SELECT ROUND(approx_percentile(CAST(json_extract_scalar(payload, '$.value') AS DOUBLE), 0.75)) AS v FROM {TBL} WHERE event_name='inp' AND {PF}",
    [{"value": None, "color": C["green"]}, {"value": 200, "color": C["yellow"]}, {"value": 500, "color": C["red"]}],
    vmax=1000, desc="양호 < 200ms | 개선필요 < 500ms | 불량 > 500ms"))
sql_rating = (
    f"SELECT event_name AS metric, "
    f"SUM(CASE WHEN json_extract_scalar(payload, '$.rating')='good' THEN 1 ELSE 0 END) AS \"양호\", "
    f"SUM(CASE WHEN json_extract_scalar(payload, '$.rating')='needs-improvement' THEN 1 ELSE 0 END) AS \"개선필요\", "
    f"SUM(CASE WHEN json_extract_scalar(payload, '$.rating')='poor' THEN 1 ELSE 0 END) AS \"불량\" "
    f"FROM {TBL} WHERE event_type='performance' AND {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(23, "CWV 등급 분포", "barchart", 0, 18, 12, 6, sql_rating,
    fieldConfig={"defaults": {"color": {"mode": "fixed"}},
        "overrides": [
            {"matcher": {"id": "byName", "options": "양호"}, "properties": [{"id": "color", "value": {"fixedColor": C["green"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "개선필요"}, "properties": [{"id": "color", "value": {"fixedColor": C["yellow"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "불량"}, "properties": [{"id": "color", "value": {"fixedColor": C["red"], "mode": "fixed"}}]},
        ]},
    options={"stacking": {"mode": "normal"}, "orientation": "horizontal", "barWidth": 0.7, "legend": {"displayMode": "list", "placement": "bottom"}}))
sql_pct_all = (
    f"SELECT "
    f"ROUND(approx_percentile(CASE WHEN event_name='lcp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.50)) AS lcp_p50, "
    f"ROUND(approx_percentile(CASE WHEN event_name='lcp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.75)) AS lcp_p75, "
    f"ROUND(approx_percentile(CASE WHEN event_name='lcp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.95)) AS lcp_p95, "
    f"ROUND(approx_percentile(CASE WHEN event_name='lcp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.99)) AS lcp_p99, "
    f"ROUND(approx_percentile(CASE WHEN event_name='inp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.50)) AS inp_p50, "
    f"ROUND(approx_percentile(CASE WHEN event_name='inp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.75)) AS inp_p75, "
    f"ROUND(approx_percentile(CASE WHEN event_name='inp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.95)) AS inp_p95, "
    f"ROUND(approx_percentile(CASE WHEN event_name='inp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.99)) AS inp_p99 "
    f"FROM {TBL} WHERE event_type='performance' AND {PF}"
)
panels.append(p(24, "LCP & INP 백분위수 (P50/P75/P95/P99)", "table", 12, 18, 12, 6, sql_pct_all,
    fieldConfig={"defaults": {"unit": "ms", "color": {"mode": "palette-classic"}, "custom": {"align": "center"}}}))

# ━━━ SECTION 4: 체류시간 분석 (page_leave 기반) ━━━
panels.append(row(350, "⏱️ 체류시간 분석", 24))
panels.append(stat(25, "평균 체류시간", 0, 25, 4, 3,
    f"SELECT ROUND(AVG({DWELL})/1000.0, 1) AS v FROM {TBL} WHERE event_name='page_leave' AND {PF}",
    C["cyan"], unit="s", decimals=1))
panels.append(stat(26, "중앙값 (P50)", 4, 25, 4, 3,
    f"SELECT ROUND(approx_percentile({DWELL}, 0.50)/1000.0, 1) AS v FROM {TBL} WHERE event_name='page_leave' AND {PF}",
    C["blue"], unit="s", decimals=1))
panels.append(stat(27, "P95 체류시간", 8, 25, 4, 3,
    f"SELECT ROUND(approx_percentile({DWELL}, 0.95)/1000.0, 1) AS v FROM {TBL} WHERE event_name='page_leave' AND {PF}",
    C["indigo"], unit="s", decimals=1))
sql_dwell_page = (
    f"SELECT json_extract_scalar(context, '$.url') AS page, "
    f"ROUND(AVG({DWELL})/1000.0, 1) AS avg_sec, COUNT(*) AS leaves "
    f"FROM {TBL} WHERE event_name='page_leave' AND {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 15"
)
panels.append(p(28, "페이지별 평균 체류시간 (초)", "barchart", 12, 25, 12, 7, sql_dwell_page,
    fieldConfig={"defaults": {"unit": "s", "color": {"mode": "fixed", "fixedColor": C["cyan"]}}},
    options={"orientation": "horizontal", "barWidth": 0.6, "xTickLabelMaxLength": 30,
             "legend": {"displayMode": "hidden"}}))
sql_dwell_hour = (
    f"SELECT hour AS h, ROUND(AVG({DWELL})/1000.0, 1) AS avg_dwell_sec "
    f"FROM {TBL} WHERE event_name='page_leave' AND {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(29, "시간별 평균 체류시간", "barchart", 0, 28, 12, 4, sql_dwell_hour,
    fieldConfig={"defaults": {"unit": "s", "color": {"mode": "fixed", "fixedColor": C["blue"]}}},
    options={"barWidth": 0.6, "legend": {"displayMode": "hidden"}}))

# ━━━ SECTION 5: 에러 ━━━
panels.append(row(400, "🔴 에러", 32))
sql_error_trend = (
    f"SELECT hour AS h, "
    f"SUM(CASE WHEN event_name='js_error' THEN 1 ELSE 0 END) AS js_error, "
    f"SUM(CASE WHEN event_name='unhandled_rejection' THEN 1 ELSE 0 END) AS unhandled_rejection, "
    f"SUM(CASE WHEN event_name NOT IN ('js_error','unhandled_rejection') AND event_type='error' THEN 1 ELSE 0 END) AS other "
    f"FROM {TBL} WHERE event_type='error' AND {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(30, "시간별 에러 추이 (유형별)", "barchart", 0, 33, 12, 6, sql_error_trend,
    fieldConfig={"defaults": {"color": {"mode": "fixed"}},
        "overrides": [
            {"matcher": {"id": "byName", "options": "js_error"}, "properties": [{"id": "color", "value": {"fixedColor": C["red"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "unhandled_rejection"}, "properties": [{"id": "color", "value": {"fixedColor": C["orange"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "other"}, "properties": [{"id": "color", "value": {"fixedColor": C["slate"], "mode": "fixed"}}]},
        ]},
    options={"stacking": {"mode": "normal"}, "barWidth": 0.7, "legend": {"displayMode": "list", "placement": "bottom"}}))
sql_error_pie = f"SELECT event_name AS type, COUNT(*) AS cnt FROM {TBL} WHERE event_type='error' AND {PF} GROUP BY 1 ORDER BY 2 DESC"
panels.append(p(31, "에러 유형 분포", "piechart", 12, 33, 6, 6, sql_error_pie,
    options={"pieType": "donut", "legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"]}}))
sql_error_impact = (
    f"SELECT event_name AS type, COUNT(*) AS total, "
    f"COUNT(DISTINCT session_id) AS sessions, COUNT(DISTINCT device_id) AS visitors "
    f"FROM {TBL} WHERE event_type='error' AND {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
)
panels.append(p(32, "에러별 영향 범위", "table", 18, 33, 6, 6, sql_error_impact,
    description="에러 유형별 영향 세션/방문자 수"))
sql_errors = (
    f"SELECT json_extract_scalar(payload, '$.message') AS error_message, "
    f"event_name AS type, COUNT(*) AS occurrences, "
    f"COUNT(DISTINCT session_id) AS sessions, "
    f"json_extract_scalar(payload, '$.filename') AS source, "
    f"MIN(from_unixtime(timestamp/1000)) AS first_seen, "
    f"MAX(from_unixtime(timestamp/1000)) AS last_seen "
    f"FROM {TBL} WHERE event_type='error' AND {PF} "
    f"GROUP BY 1, 2, 5 ORDER BY 3 DESC LIMIT 20"
)
panels.append(p(33, "에러 상세 목록 (Top 20)", "table", 0, 39, 24, 8, sql_errors,
    description="발생 빈도순 에러 목록 — 영향 세션 포함"))

# ━━━ SECTION 6: 리소스 & 네트워크 ━━━
panels.append(row(500, "🌐 리소스 & 네트워크", 47))
sql_res_type = f"SELECT event_name AS type, COUNT(*) AS cnt FROM {TBL} WHERE event_type='resource' AND {PF} GROUP BY 1"
panels.append(p(40, "리소스 유형", "piechart", 0, 48, 6, 7, sql_res_type,
    options={"pieType": "donut", "legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"]}}))
sql_res_errors = (
    f"SELECT json_extract_scalar(payload, '$.url') AS resource_url, "
    f"event_name AS type, COUNT(*) AS errors "
    f"FROM {TBL} WHERE event_type='resource' AND json_extract_scalar(payload, '$.status') >= '400' AND {PF} "
    f"GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10"
)
panels.append(p(41, "실패 리소스 Top 10 (HTTP 4xx/5xx)", "table", 6, 48, 9, 7, sql_res_errors))
sql_res_slow = (
    f"SELECT json_extract_scalar(payload, '$.url') AS url, event_name AS type, "
    f"COUNT(*) AS calls, "
    f"ROUND(AVG(CAST(json_extract_scalar(payload, '$.duration') AS DOUBLE))) AS avg_ms, "
    f"ROUND(approx_percentile(CAST(json_extract_scalar(payload, '$.duration') AS DOUBLE), 0.95)) AS p95_ms, "
    f"ROUND(AVG(CAST(json_extract_scalar(payload, '$.transferSize') AS DOUBLE))/1024, 1) AS avg_kb "
    f"FROM {TBL} WHERE event_type='resource' AND {PF} "
    f"GROUP BY 1, 2 HAVING COUNT(*) > 1 ORDER BY 4 DESC LIMIT 10"
)
panels.append(p(42, "느린 리소스 Top 10 (평균 응답시간)", "table", 15, 48, 9, 7, sql_res_slow))

# ━━━ SECTION 7: 사용자 분석 ━━━
panels.append(row(700, "👥 사용자 분석", 55))
sql_br = f"SELECT json_extract_scalar(context, '$.device.browser') AS browser, COUNT(DISTINCT session_id) AS sessions FROM {TBL} WHERE {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
panels.append(p(60, "브라우저 Top 10", "barchart", 0, 56, 8, 7, sql_br,
    fieldConfig={"defaults": {"color": {"mode": "palette-classic"}}},
    options={"orientation": "horizontal", "barWidth": 0.6}))
sql_os = f"SELECT json_extract_scalar(context, '$.device.os') AS os, COUNT(DISTINCT session_id) AS sessions FROM {TBL} WHERE {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
panels.append(p(61, "OS Top 10", "barchart", 8, 56, 8, 7, sql_os,
    fieldConfig={"defaults": {"color": {"mode": "palette-classic"}}},
    options={"orientation": "horizontal", "barWidth": 0.6}))
sql_ver = f"SELECT app_version, COUNT(DISTINCT session_id) AS sessions FROM {TBL} WHERE app_version IS NOT NULL AND {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
panels.append(p(62, "앱 버전별 세션", "barchart", 16, 56, 8, 7, sql_ver,
    fieldConfig={"defaults": {"color": {"mode": "palette-classic"}}},
    options={"orientation": "horizontal", "barWidth": 0.6}))

# ━━━ SECTION 8: 페이지별 성능 분석 ━━━
panels.append(row(800, "📄 페이지별 성능 분석", 63))
sql_views = (
    f"SELECT json_extract_scalar(context, '$.url') AS page, "
    f"COUNT(*) AS events, COUNT(DISTINCT session_id) AS sessions, "
    f"ROUND(AVG(CASE WHEN event_name='page_leave' THEN {DWELL} END)/1000.0, 1) AS dwell_sec, "
    f"ROUND(approx_percentile(CASE WHEN event_name='lcp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.75)) AS lcp_p75, "
    f"ROUND(approx_percentile(CASE WHEN event_name='cls' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.75), 3) AS cls_p75, "
    f"ROUND(approx_percentile(CASE WHEN event_name='inp' THEN CAST(json_extract_scalar(payload, '$.value') AS DOUBLE) END, 0.75)) AS inp_p75, "
    f"SUM(CASE WHEN event_type='error' THEN 1 ELSE 0 END) AS errors, "
    f"ROUND(CAST(SUM(CASE WHEN event_type='error' THEN 1 ELSE 0 END) AS DOUBLE)*100.0/NULLIF(COUNT(*),0), 1) AS error_pct "
    f"FROM {TBL} WHERE {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 20"
)
panels.append(p(70, "페이지별 체류시간·CWV·에러율", "table", 0, 64, 24, 8, sql_views,
    description="페이지별 체류시간, 핵심 웹 지표(LCP/CLS/INP) p75, 에러율 — 상위 20개"))

# ━━━ SECTION 9: 세션 탐색기 ━━━
panels.append(row(900, "🔍 세션 탐색기", 72))
sql_sess = (
    f"SELECT session_id, "
    f"json_extract_scalar(context, '$.device.browser') AS browser, "
    f"json_extract_scalar(context, '$.device.os') AS os, "
    f"COUNT(*) AS events, "
    f"SUM(CASE WHEN event_name='page_view' THEN 1 ELSE 0 END) AS views, "
    f"SUM(CASE WHEN event_type='action' THEN 1 ELSE 0 END) AS actions, "
    f"SUM(CASE WHEN event_type='error' THEN 1 ELSE 0 END) AS errors, "
    f"ROUND(SUM(CASE WHEN event_name='page_leave' THEN {DWELL} ELSE 0 END)/1000.0, 1) AS dwell_sec, "
    f"MIN(from_unixtime(timestamp/1000)) AS started, "
    f"MAX(from_unixtime(timestamp/1000)) AS ended "
    f"FROM {TBL} WHERE {PF} "
    f"GROUP BY 1, 2, 3 ORDER BY 4 DESC LIMIT 30"
)
panels.append(p(80, "세션 탐색기 (최근 30개)", "table", 0, 73, 24, 9, sql_sess,
    description="세션별 상세 — 뷰/액션/에러/총 체류시간"))


# ━━━ SECTION 10: 어제와 비교 ━━━
panels.append(row(950, "🆚 어제와 비교 (KST)", 82))


def delta_sql(metric_sql_today, metric_sql_yesterday):
    return (
        f"SELECT ROUND((t.v - y.v) * 100.0 / NULLIF(y.v, 0), 1) AS v "
        f"FROM ({metric_sql_today}) t CROSS JOIN ({metric_sql_yesterday}) y"
    )


UP_GOOD = [{"value": None, "color": C["red"]}, {"value": 0, "color": C["green"]}]
UP_BAD = [{"value": None, "color": C["green"]}, {"value": 0.1, "color": C["red"]}]

panels.append(stat_thresh(90, "페이지뷰 증감 (%)", 0, 83, 6, 3,
    delta_sql(f"SELECT COUNT(*) v FROM {TBL} WHERE event_name='page_view' AND {TDF}",
              f"SELECT COUNT(*) v FROM {TBL} WHERE event_name='page_view' AND {YDF}"),
    UP_GOOD, unit="percent", decimals=1))
panels.append(stat_thresh(91, "세션 증감 (%)", 6, 83, 6, 3,
    delta_sql(f"SELECT COUNT(DISTINCT session_id) v FROM {TBL} WHERE {TDF}",
              f"SELECT COUNT(DISTINCT session_id) v FROM {TBL} WHERE {YDF}"),
    UP_GOOD, unit="percent", decimals=1))
panels.append(stat_thresh(92, "에러 증감 (건)", 12, 83, 6, 3,
    f"SELECT (SELECT COUNT(*) FROM {TBL} WHERE event_type='error' AND {TDF}) - "
    f"(SELECT COUNT(*) FROM {TBL} WHERE event_type='error' AND {YDF}) AS v",
    UP_BAD))
panels.append(stat_thresh(93, "평균 체류시간 증감 (%)", 18, 83, 6, 3,
    delta_sql(f"SELECT AVG({DWELL}) v FROM {TBL} WHERE event_name='page_leave' AND {TDF}",
              f"SELECT AVG({DWELL}) v FROM {TBL} WHERE event_name='page_leave' AND {YDF}"),
    UP_GOOD, unit="percent", decimals=1))

# ━━━ SECTION 11: 유입·참여 분석 ━━━
panels.append(row(960, "🧭 유입·참여 분석", 86))

panels.append(stat_thresh(100, "이탈률 (%)", 0, 87, 4, 3,
    f"WITH s AS (SELECT session_id, SUM(CASE WHEN event_name='page_view' THEN 1 ELSE 0 END) pv "
    f"FROM {TBL} WHERE {TPF} GROUP BY 1) "
    f"SELECT ROUND(SUM(CASE WHEN pv = 1 THEN 1 ELSE 0 END) * 100.0 / NULLIF(SUM(CASE WHEN pv >= 1 THEN 1 ELSE 0 END), 0), 1) AS v FROM s",
    [{"value": None, "color": C["green"]}, {"value": 50, "color": C["yellow"]}, {"value": 80, "color": C["red"]}],
    unit="percent", decimals=1))
panels.append(stat(101, "세션당 페이지뷰", 4, 87, 4, 3,
    f"SELECT ROUND(CAST(SUM(CASE WHEN event_name='page_view' THEN 1 ELSE 0 END) AS DOUBLE) / NULLIF(COUNT(DISTINCT session_id), 0), 2) AS v "
    f"FROM {TBL} WHERE {TPF}", C["blue"], decimals=2))
panels.append(stat(102, "평균 세션 길이", 8, 87, 4, 3,
    f"WITH s AS (SELECT session_id, (MAX(timestamp) - MIN(timestamp)) / 1000.0 d FROM {TBL} WHERE {TPF} GROUP BY 1) "
    f"SELECT ROUND(AVG(d), 1) AS v FROM s", C["purple"], unit="s", decimals=1))
panels.append(stat_thresh(103, "에러 경험 세션 (%)", 12, 87, 4, 3,
    f"SELECT ROUND(COUNT(DISTINCT CASE WHEN event_type='error' THEN session_id END) * 100.0 / NULLIF(COUNT(DISTINCT session_id), 0), 1) AS v "
    f"FROM {TBL} WHERE {TPF}",
    [{"value": None, "color": C["green"]}, {"value": 5, "color": C["yellow"]}, {"value": 20, "color": C["red"]}],
    unit="percent", decimals=1))
panels.append(stat(104, "신규 방문자 (오늘)", 16, 87, 4, 3,
    f"SELECT COUNT(*) AS v FROM (SELECT DISTINCT device_id FROM {TBL} WHERE {TDF}) t "
    f"WHERE t.device_id NOT IN (SELECT DISTINCT device_id FROM {TBL} WHERE {AF} "
    f"AND date_parse(year || month || day, '%Y%m%d') < {KST_TODAY})", C["green"]))
panels.append(stat(105, "재방문 방문자 (오늘)", 20, 87, 4, 3,
    f"SELECT COUNT(*) AS v FROM (SELECT DISTINCT device_id FROM {TBL} WHERE {TDF}) t "
    f"WHERE t.device_id IN (SELECT DISTINCT device_id FROM {TBL} WHERE {AF} "
    f"AND date_parse(year || month || day, '%Y%m%d') < {KST_TODAY})", C["indigo"]))

sql_referrer = (
    f"SELECT CASE WHEN COALESCE(json_extract_scalar(payload, '$.referrer'), '') = '' THEN '(직접 유입)' "
    f"ELSE COALESCE(url_extract_host(json_extract_scalar(payload, '$.referrer')), '(기타)') END AS referrer, "
    f"COUNT(*) AS pageviews FROM {TBL} WHERE event_name='page_view' AND {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
)
panels.append(p(106, "유입 경로 Top 10 (referrer)", "barchart", 0, 90, 12, 7, sql_referrer,
    fieldConfig={"defaults": {"color": {"mode": "palette-classic"}}},
    options={"orientation": "horizontal", "barWidth": 0.6, "legend": {"displayMode": "hidden"}}))

sql_landing = (
    f"WITH f AS (SELECT session_id, json_extract_scalar(payload, '$.url') u, "
    f"ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY timestamp) rn "
    f"FROM {TBL} WHERE event_name='page_view' AND {PF}) "
    f"SELECT u AS landing_page, COUNT(*) AS sessions FROM f WHERE rn = 1 GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
)
panels.append(p(107, "랜딩 페이지 Top 10 (세션 첫 진입)", "table", 12, 90, 12, 7, sql_landing))

# ━━━ SECTION 12: 네트워크 & 성능 추이 ━━━
panels.append(row(970, "📡 네트워크 & 성능 추이", 97))

sql_lcp_hourly = (
    f"SELECT hour AS h, ROUND(approx_percentile(CAST(json_extract_scalar(payload, '$.value') AS DOUBLE), 0.75)) AS lcp_p75 "
    f"FROM {TBL} WHERE event_name='lcp' AND {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(110, "시간별 LCP p75 (ms)", "barchart", 0, 98, 12, 5, sql_lcp_hourly,
    fieldConfig={"defaults": {"unit": "ms", "color": {"mode": "fixed", "fixedColor": C["yellow"]}}},
    options={"barWidth": 0.6, "legend": {"displayMode": "hidden"}}))

sql_res_hourly = (
    f"SELECT hour AS h, ROUND(approx_percentile(CAST(json_extract_scalar(payload, '$.duration') AS DOUBLE), 0.95)) AS p95_ms, "
    f"ROUND(AVG(CAST(json_extract_scalar(payload, '$.duration') AS DOUBLE))) AS avg_ms "
    f"FROM {TBL} WHERE event_type='resource' AND {PF} GROUP BY 1 ORDER BY 1"
)
panels.append(p(111, "시간별 API 응답시간 (avg/p95)", "barchart", 12, 98, 12, 5, sql_res_hourly,
    fieldConfig={"defaults": {"unit": "ms", "color": {"mode": "fixed"}},
        "overrides": [
            {"matcher": {"id": "byName", "options": "p95_ms"}, "properties": [{"id": "color", "value": {"fixedColor": C["orange"], "mode": "fixed"}}]},
            {"matcher": {"id": "byName", "options": "avg_ms"}, "properties": [{"id": "color", "value": {"fixedColor": C["teal"], "mode": "fixed"}}]},
        ]},
    options={"barWidth": 0.6, "legend": {"displayMode": "list", "placement": "bottom"}}))

sql_conn = (
    f"SELECT COALESCE(NULLIF(json_extract_scalar(context, '$.connection.type'), ''), 'unknown') AS type, "
    f"COUNT(DISTINCT session_id) AS sessions FROM {TBL} WHERE {PF} GROUP BY 1 ORDER BY 2 DESC"
)
panels.append(p(112, "네트워크 유형별 세션", "piechart", 0, 103, 6, 5, sql_conn,
    options={"pieType": "donut", "legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"]}}))

panels.append(stat_thresh(113, "평균 RTT (ms)", 6, 103, 6, 5,
    f"SELECT ROUND(AVG(CAST(json_extract_scalar(context, '$.connection.rtt') AS DOUBLE))) AS v "
    f"FROM {TBL} WHERE json_extract_scalar(context, '$.connection.rtt') IS NOT NULL AND {PF}",
    [{"value": None, "color": C["green"]}, {"value": 150, "color": C["yellow"]}, {"value": 300, "color": C["red"]}],
    unit="ms"))

sql_error_pages = (
    f"SELECT json_extract_scalar(context, '$.url') AS page, COUNT(*) AS errors, "
    f"COUNT(DISTINCT session_id) AS sessions "
    f"FROM {TBL} WHERE event_type='error' AND {PF} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
)
panels.append(p(114, "에러 발생 페이지 Top 10", "table", 12, 103, 12, 5, sql_error_pages))

# ──────────────────────────────────────────────────────────────
dashboard = {
    "uid": "rum-llm-monitor",
    "title": "RUM — llm-monitor.whchoi.net (관리자 대시보드)",
    "description": "llm-monitor.whchoi.net 실사용자 모니터링 — KPI, 트래픽, CWV, 체류시간, 에러, 리소스, 사용자, 세션",
    "schemaVersion": 39, "version": 1, "editable": True,
    "tags": ["rum", "llm-monitor", "admin"],
    "time": {"from": "now-24h", "to": "now"},
    "refresh": "5m",
    "fiscalYearStartMonth": 0,
    "liveNow": False,
    "style": "dark",
    "timezone": "browser",
    "templating": {"list": [
        {"name": "page", "label": "페이지", "type": "custom",
         "current": {"text": "전체", "value": "all"},
         "options": [
             {"text": "전체", "value": "all", "selected": True},
             {"text": "대시보드 (/)", "value": "llm-monitor.whchoi.net/"},
             {"text": "모델 탐색 (/models)", "value": "/models"},
             {"text": "패리티 (/parity)", "value": "/parity"},
             {"text": "비용 (/cost)", "value": "/cost"},
             {"text": "신뢰성 (/reliability)", "value": "/reliability"},
             {"text": "효율성 (/efficiency)", "value": "/efficiency"},
             {"text": "분석 (/analysis)", "value": "/analysis"},
             {"text": "프롬프트 (/prompts)", "value": "/prompts"},
         ],
         "query": "all,llm-monitor.whchoi.net/,/models,/parity,/cost,/reliability,/efficiency,/analysis,/prompts"},
    ]},
    "panels": panels,
    "id": None,
}

payload = json.dumps({"dashboard": dashboard, "overwrite": True}).encode()
req = urllib.request.Request(
    f"{GRAFANA_URL}/api/dashboards/db", data=payload,
    headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}, method="POST"
)
try:
    resp = json.loads(urllib.request.urlopen(req).read())
    print(f"✅ 배포 완료: status={resp.get('status')}, url={resp.get('url')}")
    print(f"   대시보드 UID: rum-llm-monitor")
    print(f"   패널 수: {len(panels)}개")
except urllib.error.HTTPError as e:
    print(f"❌ HTTP {e.code} - {e.read().decode()[:500]}")
