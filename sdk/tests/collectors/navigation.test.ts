import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { NavigationCollector } from '../../src/collectors/navigation';
import type { RumEvent } from '../../src/config';

describe('NavigationCollector', () => {
  let captured: RumEvent[] = [];
  let collector: NavigationCollector;

  beforeEach(() => {
    captured = [];
    collector = new NavigationCollector({
      sessionId: 's1', deviceId: 'd1', appName: 'test-app', appVersion: '1.0.0',
      onEvent: (e) => captured.push(e),
    });
  });
  afterEach(() => { collector.destroy(); });

  it('emits page_view on init', () => {
    expect(captured.some((e) => e.event_name === 'page_view')).toBe(true);
  });

  it('detects route_change via pushState', () => {
    history.pushState({}, '', '/new-route');
    expect(captured.some((e) => e.event_name === 'route_change')).toBe(true);
    const rc = captured.find((e) => e.event_name === 'route_change')!;
    expect((rc.payload as { url: string }).url).toContain('/new-route');
  });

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
});
