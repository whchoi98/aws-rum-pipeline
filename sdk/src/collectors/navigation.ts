import type { RumEvent } from '../config';
import { getBrowserContext } from '../utils/context';

interface CollectorOptions {
  sessionId: string;
  deviceId: string;
  appName: string;
  appVersion: string;
  onEvent: (e: RumEvent) => void;
}

export class NavigationCollector {
  private readonly opts: CollectorOptions;
  private readonly onPopState: () => void;
  private readonly onVisibility: () => void;
  private readonly onPageHide: () => void;
  private readonly origPushState: typeof history.pushState;
  private readonly origReplaceState: typeof history.replaceState;

  private pageStart = Date.now();
  private currentUrl = location.href;
  private leaveSent = false;

  constructor(opts: CollectorOptions) {
    this.opts = opts;
    opts.onEvent(this.makeEvent('page_view', { url: location.href, referrer: document.referrer, duration: 0 }));

    this.origPushState = history.pushState.bind(history);
    this.origReplaceState = history.replaceState.bind(history);
    history.pushState = (...args) => {
      this.emitLeave();
      this.origPushState(...args);
      this.onRouteChange();
    };
    history.replaceState = (...args) => {
      this.emitLeave();
      this.origReplaceState(...args);
      this.onRouteChange();
    };
    this.onPopState = () => {
      this.emitLeave();
      this.onRouteChange();
    };
    window.addEventListener('popstate', this.onPopState);

    this.onVisibility = () => {
      if (document.visibilityState === 'hidden') {
        this.emitLeave();
      } else {
        // 탭 복귀 — 새 체류 구간 시작
        this.leaveSent = false;
        this.pageStart = Date.now();
      }
    };
    document.addEventListener('visibilitychange', this.onVisibility);
    this.onPageHide = () => this.emitLeave();
    window.addEventListener('pagehide', this.onPageHide);
  }

  /** 현재 페이지/라우트의 체류시간을 1회 발행 */
  private emitLeave(): void {
    if (this.leaveSent) return;
    this.leaveSent = true;
    this.opts.onEvent(this.makeEvent('page_leave', {
      url: this.currentUrl,
      duration_ms: Date.now() - this.pageStart,
    }));
  }

  private onRouteChange(): void {
    this.pageStart = Date.now();
    this.currentUrl = location.href;
    this.leaveSent = false;
    this.opts.onEvent(this.makeEvent('route_change', { url: location.href, referrer: '', duration: 0 }));
  }

  private makeEvent(name: string, payload: Record<string, unknown>): RumEvent {
    const { sessionId, deviceId, appName, appVersion } = this.opts;
    return {
      session_id: sessionId, user_id: 'anonymous', device_id: deviceId,
      app_name: appName,
      timestamp: Date.now(), platform: 'web', app_version: appVersion,
      event_type: 'navigation', event_name: name, payload,
      context: getBrowserContext(),
    };
  }

  destroy(): void {
    history.pushState = this.origPushState;
    history.replaceState = this.origReplaceState;
    window.removeEventListener('popstate', this.onPopState);
    document.removeEventListener('visibilitychange', this.onVisibility);
    window.removeEventListener('pagehide', this.onPageHide);
  }
}
