import { onLCP, onCLS, onINP } from 'web-vitals';
import type { RumEvent } from '../config';
import { getBrowserContext } from '../utils/context';

interface CollectorOptions {
  sessionId: string;
  deviceId: string;
  appName: string;
  appVersion: string;
  onEvent: (e: RumEvent) => void;
}

export class WebVitalsCollector {
  constructor(opts: CollectorOptions) {
    const emit = (name: string, value: number, rating: string, navigationType?: string) => {
      const { sessionId, deviceId, appName, appVersion } = opts;
      opts.onEvent({
        session_id: sessionId, user_id: 'anonymous', device_id: deviceId,
        app_name: appName,
        timestamp: Date.now(), platform: 'web', app_version: appVersion,
        event_type: 'performance', event_name: name,
        payload: { value, rating, navigationType: navigationType ?? 'navigate' },
        context: getBrowserContext(),
      });
    };
    onLCP((m) => emit('lcp', m.value, m.rating, m.navigationType));
    onCLS((m) => emit('cls', m.value, m.rating, m.navigationType));
    onINP((m) => emit('inp', m.value, m.rating, m.navigationType));
  }

  // web-vitals v4의 onLCP/onCLS/onINP는 구독 해제 함수를 반환하지 않으므로 no-op.
  // 다른 collector와 동일한 { destroy(): void } 인터페이스를 맞추기 위해 존재.
  destroy(): void {}
}
