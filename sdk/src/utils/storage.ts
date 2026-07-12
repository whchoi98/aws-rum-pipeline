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
