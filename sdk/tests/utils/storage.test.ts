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
