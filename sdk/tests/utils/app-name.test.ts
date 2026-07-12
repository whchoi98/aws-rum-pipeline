import { describe, it, expect } from 'vitest';
import { sanitizeAppName } from '../../src/utils/app-name';

describe('sanitizeAppName', () => {
  it('유효한 이름은 그대로 반환', () => {
    expect(sanitizeAppName('shop-web')).toBe('shop-web');
    expect(sanitizeAppName('blog2')).toBe('blog2');
  });

  it('대문자는 소문자로 변환', () => {
    expect(sanitizeAppName('Shop-Web')).toBe('shop-web');
  });

  it('허용 외 문자는 하이픈으로 치환', () => {
    expect(sanitizeAppName('shop web!')).toBe('shop-web-');
    expect(sanitizeAppName('내사이트')).toBe('----');
  });

  it('64자 초과는 절단', () => {
    expect(sanitizeAppName('a'.repeat(80))).toBe('a'.repeat(64));
  });

  it('빈 문자열은 unknown, 공백은 하이픈 치환', () => {
    expect(sanitizeAppName('')).toBe('unknown');
    expect(sanitizeAppName('   ')).toBe('---');
  });
});
