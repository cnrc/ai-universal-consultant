import { describe, expect, it } from 'vitest';
import { describeTelegramStatus } from './status';
import type { TelegramConnectionState } from '../api/telegram-api';

const base = (over: Partial<TelegramConnectionState>): TelegramConnectionState => ({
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

describe('describeTelegramStatus', () => {
  it('active показывает подтверждённый webhook и предупреждение о pending cleanup', () => {
    const desc = describeTelegramStatus(
      base({
        status: 'active',
        is_active: true,
        webhook: {
          status: 'configured',
          configured_at: '2026-12-01T10:00:00Z',
          last_error: null,
          verified: true,
          cleanup_pending: true,
        },
      })
    );
    expect(desc.tone).toBe('success');
    expect(desc.title).toContain('подтверждён');
    expect(desc.detail).toContain('Снятие webhook');
  });

  it('active без подтверждения секрета показывает предупреждение и советует повторить настройку', () => {
    const desc = describeTelegramStatus(
      base({
        status: 'active',
        is_active: true,
        webhook: {
          status: 'configured',
          configured_at: '2026-12-01T10:00:00Z',
          last_error: null,
          verified_at: '2026-12-01T10:00:00Z',
          verified: true,
          signature_verified: false,
          cleanup_pending: false,
        },
      })
    );
    expect(desc.tone).toBe('warning');
    expect(desc.title).toContain('адрес webhook подтверждён');
    expect(desc.detail).toContain('только URL webhook');
    expect(desc.detail).toContain('повторите настройку webhook');
  });

  it('legacy_unverified сообщает об отключённом старом подключении и переподключении', () => {
    const active = describeTelegramStatus(
      base({ status: 'legacy_unverified', is_active: true })
    );
    expect(active.tone).toBe('warning');
    expect(active.title).toContain('отключено');
    expect(active.detail).toContain('Введите Bot Token заново');

    const inactive = describeTelegramStatus(
      base({ status: 'legacy_unverified', is_active: false })
    );
    expect(inactive.title).toContain('отключено');
  });

  it('webhook_error показывает безопасную ошибку настройки', () => {
    const desc = describeTelegramStatus(
      base({
        status: 'webhook_error',
        webhook: {
          status: 'error',
          configured_at: null,
          last_error: 'Telegram не смог найти адрес приложения.',
        },
      })
    );
    expect(desc.tone).toBe('error');
    expect(desc.detail).toBe('Telegram не смог найти адрес приложения.');
  });
});
