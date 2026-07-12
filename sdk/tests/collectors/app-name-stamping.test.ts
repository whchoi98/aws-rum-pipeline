import { describe, it, expect, afterEach } from 'vitest';
import { NavigationCollector } from '../../src/collectors/navigation';
import { ErrorCollector } from '../../src/collectors/error';
import type { RumEvent } from '../../src/config';

const OPTS = { sessionId: 's1', deviceId: 'd1', appName: 'shop-web', appVersion: '1.0.0' };

describe('app_name 스탬핑', () => {
  let collector: { destroy(): void } | null = null;
  afterEach(() => { collector?.destroy(); collector = null; });

  it('NavigationCollector 이벤트에 app_name 포함', () => {
    const captured: RumEvent[] = [];
    collector = new NavigationCollector({ ...OPTS, onEvent: (e) => captured.push(e) });
    expect(captured[0].app_name).toBe('shop-web');
  });

  it('ErrorCollector 이벤트에 app_name 포함', () => {
    const captured: RumEvent[] = [];
    collector = new ErrorCollector({ ...OPTS, onEvent: (e) => captured.push(e) });
    window.dispatchEvent(new ErrorEvent('error', { message: 'boom', filename: 'app.js' }));
    expect(captured[0].app_name).toBe('shop-web');
  });
});
