import type { RumConfig, RumEvent } from './config';
import { EventBuffer } from './buffer';
import { Transport } from './transport';
import { sanitizeAppName } from './utils/app-name';
import { getBrowserContext } from './utils/context';
import { getOrCreateDeviceId, SessionManager } from './utils/storage';
import { ErrorCollector } from './collectors/error';
import { NavigationCollector } from './collectors/navigation';
import { WebVitalsCollector } from './collectors/web-vitals';
import { ResourceCollector } from './collectors/resource';

let _instance: RumSDKInstance | null = null;

interface RumSDKInstance {
  buffer: EventBuffer;
  transport: Transport;
  collectors: { destroy(): void }[];
  session: SessionManager;
  deviceId: string;
  userId: string;
  appName: string;
}

export class RumSDK {
  static init(config: RumConfig): void {
    if (_instance) return;
    if (Math.random() > (config.sampleRate ?? 1.0)) return;

    const session = new SessionManager();
    const sessionId = session.current();
    const deviceId = getOrCreateDeviceId();
    const appName = sanitizeAppName(config.appName);
    if (appName !== config.appName) {
      console.warn('[RumSDK] appName sanitized to', appName);
    }
    const transport = new Transport({ endpoint: config.endpoint, apiKey: config.apiKey });

    const buffer = new EventBuffer({
      maxBatchSize: config.maxBatchSize ?? 10,
      flushInterval: config.flushInterval ?? 30000,
      onFlush: (events) => transport.send(events),
    });

    const collectorOpts = {
      sessionId, deviceId, appName, appVersion: config.appVersion,
      onEvent: (e: RumEvent) => buffer.add({ ...e, session_id: session.current() }),
    };

    const collectors = [
      new ErrorCollector(collectorOpts),
      new NavigationCollector(collectorOpts),
      new WebVitalsCollector(collectorOpts),
      new ResourceCollector(collectorOpts),
    ];

    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') {
        buffer.flushSync((events) => transport.sendBeacon(events, config.endpoint, config.apiKey));
      }
    });

    _instance = { buffer, transport, collectors, session, deviceId, appName, userId: 'anonymous' };
  }

  static destroy(): void {
    if (!_instance) return;
    _instance.buffer.flush();
    _instance.buffer.destroy();
    _instance.collectors.forEach((c) => c.destroy());
    _instance = null;
  }

  static setUser(userId: string): void {
    if (_instance) _instance.userId = userId;
  }

  static addCustomEvent(name: string, payload: object): void {
    if (!_instance) return;
    _instance.buffer.add({
      session_id: _instance.session.current(), user_id: _instance.userId,
      device_id: _instance.deviceId, app_name: _instance.appName,
      timestamp: Date.now(),
      platform: 'web', app_version: '', event_type: 'action',
      event_name: name, payload: payload as Record<string, unknown>,
      context: getBrowserContext(),
    });
  }
}

export type { RumConfig, RumEvent } from './config';
