import { describe, it, expect } from 'vitest';
import { extractInviteToken } from './invite-token';

describe('extractInviteToken', () => {
  it('достаёт токен из фрагмента', () => {
    expect(extractInviteToken('#token=abc-DEF_123')).toBe('abc-DEF_123');
  });

  it('работает и без ведущего #', () => {
    expect(extractInviteToken('token=abc')).toBe('abc');
  });

  it.each(['', '#', '#token=', '#other=1', '#token=%20'])('возвращает null для %j', (hash) => {
    expect(extractInviteToken(hash)).toBeNull();
  });
});
