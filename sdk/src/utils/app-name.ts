/** app_name sanitize — transform Lambda의 _sanitize_app_name과 동일 의미 유지 */
export function sanitizeAppName(raw: string): string {
  const cleaned = raw.toLowerCase().replace(/[^a-z0-9-]/g, '-').slice(0, 64);
  return cleaned.length === 0 ? 'unknown' : cleaned;
}
