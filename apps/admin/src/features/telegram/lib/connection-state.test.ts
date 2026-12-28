import { describe, expect, it } from 'vitest';
import type { TelegramConnectionState } from '../api/telegram-api';
import {
  classifyConnectionMutation,
  readRefetchedConnectionState,
} from './connection-state';

const base = (
  over: Partial<TelegramConnectionState> = {}
): TelegramConnectionState => ({
  agent_id: 'a1',
  status: 'not_connected',
  is_active: false,
  bot: null,
  token_masked: null,
  verified_at: null,
  webhook: {
    status: 'not_configured',
    configured_at: null,
    last_error: null,
    verified_at: null,
    verified: false,
    cleanup_pending: false,
  },
  last_error: null,
  ...over,
});

const active = (over: Partial<TelegramConnectionState> = {}) =>
  base({
    status: 'active',
    is_active: true,
    bot: { bot_id: 111, username: 'bot', first_name: 'Bot' },
    token_masked: '111:••••',
    verified_at: '2026-01-01T00:00:00Z',
    webhook: {
      status: 'configured',
      configured_at: '2026-01-01T00:00:00Z',
      last_error: null,
      verified_at: '2026-01-01T00:00:00Z',
      verified: true,
      cleanup_pending: false,
    },
    ...over,
  });

describe('readRefetchedConnectionState', () => {
  it('не принимает cached data при error refetch', () => {
    const cached = base();
    expect(
      readRefetchedConnectionState({
        status: 'error',
        isError: true,
        isSuccess: false,
        data: cached,
      })
    ).toBeNull();
  });

  it('возвращает data только при успешном refetch, включая not_connected', () => {
    const notConnected = base();
    expect(
      readRefetchedConnectionState({
        status: 'success',
        isError: false,
        isSuccess: true,
        data: notConnected,
      })
    ).toBe(notConnected);
    expect(readRefetchedConnectionState(null)).toBeNull();
    expect(
      readRefetchedConnectionState({ status: 'success', isSuccess: true })
    ).toBeNull();
  });
});

describe('classifyConnectionMutation', () => {
  const expectedBotA = { botId: 111 };
  const expectedBotB = { botId: 222 };

  it('pending — это намерение, а не применение операции', () => {
    const pending = base({
      status: 'pending',
      bot: { bot_id: 111, username: 'bot', first_name: 'Bot' },
    });
    expect(classifyConnectionMutation(base(), pending, expectedBotA)).toBe(
      'pending'
    );
    expect(classifyConnectionMutation(active(), pending, expectedBotA)).toBe(
      'pending'
    );
  });

  it('webhook_error, legacy_unverified и not_connected различаются', () => {
    expect(
      classifyConnectionMutation(
        base(),
        base({ status: 'webhook_error' }),
        expectedBotA
      )
    ).toBe('failed');
    expect(
      classifyConnectionMutation(
        base(),
        base({ status: 'legacy_unverified' }),
        expectedBotA
      )
    ).toBe('unverified');
    expect(classifyConnectionMutation(base(), base(), expectedBotA)).toBe(
      'unchanged'
    );
    expect(
      classifyConnectionMutation(active(), base(), expectedBotA)
    ).toBe('not_connected');
  });

  it('active применяется только для ожидаемого бота и при реальном изменении', () => {
    const before = active();
    expect(
      classifyConnectionMutation(base(), active(), expectedBotA)
    ).toBe('applied');
    expect(classifyConnectionMutation(before, active(), expectedBotA)).toBe(
      'unchanged'
    );
    expect(
      classifyConnectionMutation(
        before,
        active({ bot: { bot_id: 222, username: 'bot2', first_name: 'Bot2' } }),
        expectedBotB
      )
    ).toBe('applied');
    expect(
      classifyConnectionMutation(
        before,
        active({
          verified_at: '2026-01-02T00:00:00Z',
        }),
        expectedBotA
      )
    ).toBe('applied');
  });

  it('замена A→B не подтверждается, если активен прежний бот A', () => {
    // Другой администратор обновил только webhook.verified_at у A.
    const refreshedOld = active({
      webhook: {
        ...active().webhook,
        verified_at: '2026-01-02T00:00:00Z',
      },
    });
    expect(
      classifyConnectionMutation(active(), refreshedOld, expectedBotB)
    ).toBe('unverified');
  });

  it('изменение одного webhook.verified_at у того же бота не подтверждает операцию', () => {
    const before = active();
    const afterVerifyOtherAdmin = active({
      webhook: {
        ...before.webhook,
        verified_at: '2026-01-02T00:00:00Z',
      },
    });
    expect(
      classifyConnectionMutation(before, afterVerifyOtherAdmin, expectedBotA)
    ).toBe('unchanged');
  });

  it('без ожидаемого botId active не считается применённой операцией', () => {
    expect(classifyConnectionMutation(base(), active(), { botId: null })).toBe(
      'unverified'
    );
  });
});
