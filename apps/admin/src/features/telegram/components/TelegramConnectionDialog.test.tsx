// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { TelegramConnectionState, TelegramTokenCheck } from '../api/telegram-api';

const TOKEN_B = '222222222:AAH_tokenB_0123456789abcdefghijklmnop';
const BOT_B = { bot_id: 222222222, username: 'bot_b', first_name: 'Bot B' };

const activeState: TelegramConnectionState = {
  agent_id: 'agent-1',
  status: 'active',
  is_active: true,
  bot: { bot_id: 111111111, username: 'bot_a', first_name: 'Bot A' },
  token_masked: '111111111:••••••••••••',
  verified_at: '2026-12-01T10:00:00Z',
  webhook: {
    status: 'configured',
    configured_at: '2026-12-01T10:00:01Z',
    last_error: null,
    verified_at: '2026-12-01T10:00:01Z',
    verified: true,
    signature_verified: true,
    cleanup_pending: false,
  },
  last_error: null,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const mockGetState = vi.fn();
const mockCheckToken = vi.fn();
const mockConnect = vi.fn();
const mockRetry = vi.fn();
const mockVerify = vi.fn();
const mockDisconnect = vi.fn();
const mockCancelPending = vi.fn();

vi.mock('../api/telegram-api', () => ({
  telegramApi: {
    getState: (...args: unknown[]) => mockGetState(...args),
    checkToken: (...args: unknown[]) => mockCheckToken(...args),
    connect: (...args: unknown[]) => mockConnect(...args),
    retryWebhook: (...args: unknown[]) => mockRetry(...args),
    verifyWebhook: (...args: unknown[]) => mockVerify(...args),
    disconnect: (...args: unknown[]) => mockDisconnect(...args),
    cancelPending: (...args: unknown[]) => mockCancelPending(...args),
  },
}));

vi.mock('@/shared/hooks/use-toast', () => ({
  useToast: () => ({
    success: vi.fn(),
    error: vi.fn(),
  }),
}));

vi.mock('@/providers/TenantProvider', () => ({
  useTenant: () => ({ currentTenantId: 'tenant-1' }),
}));

vi.mock('@/api/client', () => {
  class ApiAbortError extends Error {
    constructor(message = 'Запрос отменён.') {
      super(message);
      this.name = 'ApiAbortError';
    }
  }
  class ApiTimeoutError extends Error {
    constructor(message = 'Превышено время ожидания.') {
      super(message);
      this.name = 'ApiTimeoutError';
    }
  }
  return { ApiAbortError, ApiTimeoutError };
});

import { TelegramConnectionDialog } from './TelegramConnectionDialog';

function renderDialog() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <TelegramConnectionDialog
        agentId="agent-1"
        agentName="Agent"
        open
        onOpenChange={() => undefined}
      />
    </QueryClientProvider>
  );
}

describe('TelegramConnectionDialog — refetch и согласованность поля токена', () => {
  beforeEach(() => {
    mockGetState.mockReset();
    mockCheckToken.mockReset();
    mockConnect.mockReset();
    mockRetry.mockReset();
    mockVerify.mockReset();
    mockDisconnect.mockReset();
    mockCancelPending.mockReset();
  });

  afterEach(() => {
    cleanup();
  });

  it('проверенный токен → неудачная замена → refetch → поле и контроллер согласованы', async () => {
    const refetchDeferred = deferred<TelegramConnectionState>();
    mockGetState
      .mockResolvedValueOnce(activeState)
      .mockImplementationOnce(() => refetchDeferred.promise)
      .mockResolvedValue(activeState);
    mockCheckToken.mockResolvedValue({
      valid: true,
      bot: BOT_B,
      already_connected_to_this_agent: false,
    } satisfies TelegramTokenCheck);
    mockConnect.mockRejectedValue(new Error('Telegram отклонил webhook'));

    renderDialog();

    fireEvent.click(await screen.findByRole('button', { name: 'Заменить токен' }));
    const input = (await screen.findByLabelText('Bot Token')) as HTMLInputElement;
    fireEvent.change(input, { target: { value: TOKEN_B } });

    fireEvent.click(screen.getByRole('button', { name: 'Проверить токен' }));
    const saveButton = await screen.findByRole('button', {
      name: 'Заменить и настроить webhook',
    });
    fireEvent.click(saveButton);

    // Идёт фоновый refetch после ошибки замены: форма и поле не должны
    // размонтироваться, введённый токен остаётся видимым.
    await waitFor(() => expect(mockGetState).toHaveBeenCalledTimes(2));
    expect(screen.getByLabelText('Bot Token')).toBe(input);
    expect(input.value).toBe(TOKEN_B);

    // Refetch завершился ошибкой: форма скрывается, контроллер синхронно
    // стирает проверенный токен.
    refetchDeferred.reject(new Error('offline'));
    fireEvent.click(await screen.findByRole('button', { name: 'Повторить' }));

    // Повторная загрузка прошла: форма снова показана (режим замены), но поле
    // пустое и кнопка сохранения недоступна — скрытого секрета больше нет.
    const inputAfter = (await screen.findByLabelText(
      'Bot Token'
    )) as HTMLInputElement;
    await waitFor(() => expect(inputAfter.value).toBe(''));
    expect(
      screen.queryByRole('button', { name: 'Заменить и настроить webhook' })
    ).toBeNull();
    expect(
      (screen.getByRole('button', { name: 'Проверить токен' }) as HTMLButtonElement)
        .disabled
    ).toBe(true);
  });
});
