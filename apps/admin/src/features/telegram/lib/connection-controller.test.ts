import { describe, expect, it, vi } from 'vitest';
import type {
  TelegramBotInfo,
  TelegramConnectionState,
  TelegramTokenCheck,
} from '../api/telegram-api';
import {
  MSG_PENDING_UNCONFIRMED,
  MSG_REPLACE_FAILED,
  MSG_TIMEOUT_CONNECT_APPLIED,
  MSG_TIMEOUT_CONNECT_NO_CHANGE,
  MSG_TIMEOUT_CONNECT_PENDING,
  MSG_TIMEOUT_CONNECT_REFRESH_FAILED,
  MSG_TIMEOUT_CONNECT_UNVERIFIED,
  MSG_TIMEOUT_DISCONNECT_ACTIVE,
  MSG_TIMEOUT_DISCONNECT_REFRESH_FAILED,
  MSG_TIMEOUT_RETRY_REFRESH_FAILED,
  TelegramDialogController,
  type TelegramDialogDeps,
} from './connection-controller';

const TOKEN_A = '111111111:AAH_tokenA_0123456789abcdefghijklmnop';
const TOKEN_B = '222222222:AAH_tokenB_0123456789abcdefghijklmnop';

const BOT_A: TelegramBotInfo = {
  bot_id: 111111111,
  username: 'bot_a',
  first_name: 'Bot A',
};
const BOT_B: TelegramBotInfo = {
  bot_id: 222222222,
  username: 'bot_b',
  first_name: 'Bot B',
};

const AGENT_ID = '11111111-1111-1111-1111-111111111111';

function connectedState(
  bot: TelegramBotInfo = BOT_A,
  overrides: Partial<TelegramConnectionState> = {}
): TelegramConnectionState {
  return {
    agent_id: AGENT_ID,
    status: 'active',
    is_active: true,
    bot,
    token_masked: `${bot.bot_id}:••••••••••••`,
    verified_at: '2026-12-01T10:00:00Z',
    webhook: {
      status: 'configured',
      configured_at: '2026-12-01T10:00:01Z',
      last_error: null,
      verified_at: '2026-12-01T10:00:01Z',
      verified: true,
      cleanup_pending: false,
    },
    last_error: null,
    ...overrides,
  };
}

function notConnectedState(): TelegramConnectionState {
  return {
    agent_id: AGENT_ID,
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
  };
}

function pendingState(bot: TelegramBotInfo = BOT_A): TelegramConnectionState {
  return {
    agent_id: AGENT_ID,
    status: 'pending',
    is_active: false,
    bot,
    token_masked: `${bot.bot_id}:••••••••••••`,
    verified_at: '2026-12-01T10:00:00Z',
    webhook: {
      status: 'pending',
      configured_at: null,
      last_error: null,
      verified_at: null,
      verified: false,
      cleanup_pending: false,
    },
    last_error: null,
  };
}

function checkResult(bot: TelegramBotInfo = BOT_A): TelegramTokenCheck {
  return {
    valid: true,
    bot,
    already_connected_to_this_agent: false,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup(options: {
  initial?: TelegramConnectionState | null;
  overrides?: Partial<TelegramDialogDeps>;
} = {}) {
  let currentState: TelegramConnectionState | null =
    options.initial === undefined ? notConnectedState() : options.initial;
  const toasts: Array<[string, string]> = [];
  const states: TelegramConnectionState[] = [];
  const deps: TelegramDialogDeps = {
    agentId: 'agent-1',
    tenantId: 'tenant-1',
    getConnectionState: () => currentState,
    fetchConnectionState: vi.fn(async () => currentState),
    checkToken: vi.fn(async () => checkResult()),
    connectToken: vi.fn(async () => connectedState()),
    retryWebhook: vi.fn(async () => connectedState()),
    verifyWebhook: vi.fn(async () => connectedState()),
    disconnect: vi.fn(async () => notConnectedState()),
    cancelPending: vi.fn(async () => connectedState()),
    onState: vi.fn((state: TelegramConnectionState) => {
      currentState = state;
      states.push(state);
    }),
    onToast: vi.fn((kind: 'success' | 'error', message: string) => {
      toasts.push([kind, message]);
    }),
    ...options.overrides,
  };
  const controller = new TelegramDialogController(deps);
  return {
    controller,
    deps,
    toasts,
    states,
    getState: () => currentState,
    setState: (state: TelegramConnectionState | null) => {
      currentState = state;
    },
  };
}

async function verifiedController(
  options: { initial?: TelegramConnectionState | null; token?: string } = {}
) {
  const ctx = setup(options);
  ctx.controller.setToken(options.token ?? TOKEN_A);
  await ctx.controller.check();
  return ctx;
}

describe('TelegramDialogController — token lifecycle', () => {
  it('держит токен только в приватном поле и не отдаёт его в snapshot', async () => {
    const ctx = setup();
    ctx.controller.setToken(TOKEN_A);
    const snapshot = ctx.controller.getSnapshot();
    expect(snapshot.hasToken).toBe(true);
    expect(snapshot.formatOk).toBe(true);
    expect(JSON.stringify(snapshot)).not.toContain(TOKEN_A);
    expect(JSON.stringify(snapshot)).not.toContain('AAH_tokenA');
    // Токен не хранится перечислимым свойством контроллера (React DevTools).
    expect(Object.keys(ctx.controller)).not.toContain('token');
    expect(
      (ctx.controller as unknown as Record<string, unknown>).token
    ).toBeUndefined();
  });

  it('невалидный формат не вызывает API и показывает безопасную ошибку', async () => {
    const ctx = setup();
    ctx.controller.setToken('not-a-token');
    await ctx.controller.check();
    expect(ctx.deps.checkToken).not.toHaveBeenCalled();
    expect(ctx.controller.getSnapshot().verified).toBe(false);
    expect(ctx.controller.getSnapshot().error).toContain('некорректно');
    expect(ctx.controller.getSnapshot().error).not.toContain('not-a-token');
  });

  it('успешная проверка подтверждает токен, изменение токена сбрасывает проверку', async () => {
    const ctx = setup();
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    expect(ctx.deps.checkToken).toHaveBeenCalledWith(
      TOKEN_A,
      expect.any(AbortSignal)
    );
    let snap = ctx.controller.getSnapshot();
    expect(snap.verified).toBe(true);
    expect(snap.verifiedBot).toEqual(BOT_A);
    expect(snap.canSave).toBe(true);

    ctx.controller.setToken(TOKEN_B);
    snap = ctx.controller.getSnapshot();
    expect(snap.verified).toBe(false);
    expect(snap.verifiedBot).toBeNull();
    expect(snap.canSave).toBe(false);
  });

  it('редактирование заблокировано во время запроса, а устаревший результат после закрытия игнорируется', async () => {
    const pending = deferred<TelegramTokenCheck>();
    const ctx = setup({
      overrides: { checkToken: vi.fn(() => pending.promise) },
    });
    ctx.controller.setToken(TOKEN_A);
    const checkPromise = ctx.controller.check();
    let snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBe('check');
    expect(snap.canClose).toBe(false);

    // Ввод игнорируется, пока идёт запрос.
    ctx.controller.setToken(TOKEN_B);
    expect(ctx.controller.getSnapshot().hasToken).toBe(true);

    // Закрыть во время запроса нельзя.
    expect(ctx.controller.requestClose()).toBe(false);

    // Принудительный release (как размонтирование/смена контекста) стирает токен.
    ctx.controller.release();
    snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.busy).toBeNull();

    pending.resolve(checkResult(BOT_A));
    await checkPromise;
    snap = ctx.controller.getSnapshot();
    expect(snap.verified).toBe(false);
    expect(snap.verifiedBot).toBeNull();
  });

  it('ошибка проверки редактируется: токен не попадает в текст ошибки', async () => {
    const ctx = setup({
      overrides: {
        checkToken: vi.fn(async () => {
          throw new Error(`upstream rejected ${TOKEN_A}`);
        }),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).not.toBeNull();
    expect(snap.error).not.toContain(TOKEN_A);
    expect(snap.error).not.toContain('AAH_tokenA');
    expect(snap.error).toContain('••••');
    expect(snap.busy).toBeNull();
    expect(snap.verified).toBe(false);
  });

  it('requestClose в покое стирает токен и увеличивает clearInputNonce', async () => {
    const ctx = await verifiedController();
    const before = ctx.controller.getSnapshot().clearInputNonce;
    expect(ctx.controller.requestClose()).toBe(true);
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.verified).toBe(false);
    expect(snap.clearInputNonce).toBeGreaterThan(before);
    expect(snap.editing).toBe(false);
  });

  it('release не ломает контроллер (StrictMode): после очистки можно снова ввести токен', async () => {
    const ctx = setup();
    ctx.controller.setToken(TOKEN_A);
    ctx.controller.release();
    expect(ctx.controller.getSnapshot().hasToken).toBe(false);
    ctx.controller.setToken(TOKEN_B);
    await ctx.controller.check();
    expect(ctx.controller.getSnapshot().verified).toBe(true);
  });
});

describe('TelegramDialogController — save/connect/replace', () => {
  it('успешное первое подключение очищает токен и показывает успех', async () => {
    const ctx = await verifiedController();
    await ctx.controller.save();
    expect(ctx.deps.connectToken).toHaveBeenCalledWith(
      TOKEN_A,
      expect.any(AbortSignal),
      expect.any(String)
    );
    expect(ctx.deps.onState).toHaveBeenCalledWith(connectedState(BOT_A));
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.editing).toBe(false);
    expect(snap.busy).toBeNull();
    expect(ctx.toasts).toContainEqual(['success', 'Telegram-бот подключён']);
  });

  it('успешная замена показывает результат замены и предупреждение о pending cleanup', async () => {
    const stateWithCleanup = connectedState(BOT_B, {
      webhook: {
        ...connectedState(BOT_B).webhook,
        cleanup_pending: true,
      },
    });
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: { connectToken: vi.fn(async () => stateWithCleanup) },
    });
    ctx.controller.startEditing();
    ctx.controller.setToken(TOKEN_B);
    await ctx.controller.check();
    await ctx.controller.save();
    expect(ctx.toasts).toContainEqual(['success', 'Telegram-бот заменён']);
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.notice).toContain('Снятие webhook');
    expect(snap.editing).toBe(false);
  });

  it('неудачная замена сохраняет прежнего бота и явно сообщает об этом', async () => {
    const oldState = connectedState(BOT_A);
    const ctx = setup({
      initial: oldState,
      overrides: {
        connectToken: vi.fn(async () => {
          throw new Error('Telegram отклонил webhook');
        }),
        fetchConnectionState: vi.fn(async () => oldState),
      },
    });
    ctx.controller.startEditing();
    ctx.controller.setToken(TOKEN_B);
    await ctx.controller.check();
    await ctx.controller.save();

    const snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBeNull();
    expect(snap.error).toContain(MSG_REPLACE_FAILED);
    expect(snap.error).toContain('Telegram отклонил webhook');
    expect(snap.editing).toBe(true);
    expect(snap.hasToken).toBe(true);
    expect(ctx.deps.fetchConnectionState).toHaveBeenCalled();
    expect(ctx.deps.onState).toHaveBeenCalledWith(oldState);
    expect(ctx.toasts.some(([kind, text]) => kind === 'error' && text.includes(MSG_REPLACE_FAILED))).toBe(
      true
    );
  });

  it('ошибка первого подключения оставляет форму с токеном для повтора', async () => {
    const ctx = setup({
      overrides: {
        connectToken: vi.fn(async () => {
          throw new Error('Этот бот уже подключён к другому агенту.');
        }),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).toContain('уже подключён');
    expect(snap.hasToken).toBe(true);
    expect(snap.verified).toBe(true);
    expect(snap.busy).toBeNull();
  });

  it('таймаут подключения: перечитывает состояние, применяет изменения и очищает токен', async () => {
    let sentOperationId: string | undefined;
    let applied = connectedState(BOT_A);
    const ctx = setup({
      overrides: {
        connectToken: vi.fn(async (_token, _signal, operationId) => {
          sentOperationId = operationId;
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => {
          applied = connectedState(BOT_A, {
            connection_operation_id: sentOperationId ?? null,
          });
          return applied;
        }),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    expect(sentOperationId).toBeTruthy();
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.editing).toBe(false);
    expect(snap.error).toBeNull();
    expect(snap.notice).toBe(MSG_TIMEOUT_CONNECT_APPLIED);
    expect(ctx.deps.onState).toHaveBeenCalledWith(applied);
    expect(ctx.toasts).toContainEqual(['success', MSG_TIMEOUT_CONNECT_APPLIED]);
  });

  it('таймаут reconnect того же бота другим администратором: unverified без успеха', async () => {
    const oldState = connectedState(BOT_A, {
      connection_operation_id: 'op-old',
    });
    let sentOperationId: string | undefined;
    const otherAdminState = connectedState(BOT_A, {
      verified_at: '2026-12-02T10:00:00Z',
      connection_operation_id: 'op-other-admin',
    });
    const ctx = setup({
      initial: oldState,
      overrides: {
        connectToken: vi.fn(async (_token, _signal, operationId) => {
          sentOperationId = operationId;
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => otherAdminState),
      },
    });
    ctx.controller.startEditing();
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    expect(sentOperationId).toBeTruthy();
    expect(sentOperationId).not.toBe('op-other-admin');
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).toBeNull();
    expect(snap.notice).toBe(MSG_TIMEOUT_CONNECT_UNVERIFIED);
    expect(snap.notice).not.toBe(MSG_TIMEOUT_CONNECT_APPLIED);
    expect(ctx.toasts.some(([kind]) => kind === 'success')).toBe(false);
  });

  it('таймаут подключения без изменений: очищает токен и даёт безопасный повтор', async () => {
    const ctx = setup({
      overrides: {
        connectToken: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => notConnectedState()),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    const nonceBefore = ctx.controller.getSnapshot().clearInputNonce;
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.clearInputNonce).toBeGreaterThan(nonceBefore);
    expect(snap.error).toBe(MSG_TIMEOUT_CONNECT_NO_CHANGE);
    expect(snap.busy).toBeNull();

    // Безопасный повтор: заново вводим токен, проверяем, сохраняем.
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    expect(ctx.controller.getSnapshot().verified).toBe(true);
  });

  it('таймаут подключения и неудачный refetch: токен очищен, ошибка безопасна', async () => {
    const ctx = setup({
      overrides: {
        connectToken: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => {
          throw new Error('offline');
        }),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.error).toBe(MSG_TIMEOUT_CONNECT_REFRESH_FAILED);
  });

  it('нельзя сохранить без успешной проверки', async () => {
    const ctx = setup();
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.save();
    expect(ctx.deps.connectToken).not.toHaveBeenCalled();
    expect(ctx.controller.getSnapshot().hasToken).toBe(true);
  });

  it('pending-ответ backend после сохранения не выдаётся за успех или отказ', async () => {
    const ctx = setup({
      overrides: { connectToken: vi.fn(async () => pendingState()) },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.error).toBeNull();
    expect(snap.notice).toBe(MSG_PENDING_UNCONFIRMED);
    expect(ctx.toasts).toHaveLength(0);
    expect(ctx.deps.onState).toHaveBeenCalledWith(pendingState());
  });

  it('timeout + backend в pending: не сообщает «изменения применены» и не теряет pending', async () => {
    const pending = pendingState();
    const ctx = setup({
      overrides: {
        connectToken: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => pending),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.error).toBeNull();
    expect(snap.notice).toBe(MSG_TIMEOUT_CONNECT_PENDING);
    expect(snap.notice).not.toBe(MSG_TIMEOUT_CONNECT_APPLIED);
    expect(ctx.deps.onState).toHaveBeenCalledWith(pending);
    expect(ctx.toasts.some(([kind]) => kind === 'success')).toBe(false);
  });

  it('замена A→B с timeout не показывает успех, если другой админ обновил только webhook.verified_at у A', async () => {
    const oldState = connectedState(BOT_A);
    const refreshedOld = connectedState(BOT_A, {
      webhook: {
        ...connectedState(BOT_A).webhook,
        verified_at: '2026-12-02T10:00:00Z',
      },
    });
    const ctx = setup({
      initial: oldState,
      overrides: {
        checkToken: vi.fn(async () => checkResult(BOT_B)),
        connectToken: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => refreshedOld),
      },
    });
    ctx.controller.startEditing();
    ctx.controller.setToken(TOKEN_B);
    await ctx.controller.check();
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).toBeNull();
    expect(snap.notice).not.toBe(MSG_TIMEOUT_CONNECT_APPLIED);
    expect(snap.notice ?? '').not.toContain('применены');
    expect(ctx.toasts.some(([kind]) => kind === 'success')).toBe(false);
    expect(ctx.toasts.some(([kind]) => kind === 'error')).toBe(false);
  });

  it('failed refetch с cached data не принимается за «подключение не изменилось»', async () => {
    const cached = notConnectedState();
    const ctx = setup({
      initial: cached,
      overrides: {
        connectToken: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        // Хук после ошибки refetch вернул null, хотя cached state остался старым.
        fetchConnectionState: vi.fn(async () => null),
      },
    });
    ctx.controller.setToken(TOKEN_A);
    await ctx.controller.check();
    await ctx.controller.save();
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.error).toBe(MSG_TIMEOUT_CONNECT_REFRESH_FAILED);
    expect(snap.error).not.toBe(MSG_TIMEOUT_CONNECT_NO_CHANGE);
    expect(ctx.deps.onState).not.toHaveBeenCalled();
    expect(ctx.toasts).toContainEqual(['error', MSG_TIMEOUT_CONNECT_REFRESH_FAILED]);
  });
});

describe('TelegramDialogController — webhook actions', () => {
  it('retryWebhook успех обновляет состояние и показывает тост', async () => {
    const ctx = setup({ initial: connectedState(BOT_A) });
    await ctx.controller.retryWebhook();
    expect(ctx.deps.retryWebhook).toHaveBeenCalled();
    expect(ctx.deps.onState).toHaveBeenCalled();
    expect(ctx.toasts).toContainEqual(['success', 'Webhook настроен']);
  });

  it('retryWebhook таймаут перечитывает состояние и не врёт об успехе', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: {
        retryWebhook: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () =>
          connectedState(BOT_A, {
            status: 'webhook_error',
            is_active: false,
            webhook: {
              status: 'error',
              configured_at: null,
              last_error: 'bad',
              verified_at: null,
              verified: false,
              cleanup_pending: false,
            },
          })
        ),
      },
    });
    await ctx.controller.retryWebhook();
    const snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBeNull();
    expect(snap.error).toContain('webhook не подтверждён');
    expect(ctx.toasts).toContainEqual(['error', snap.error]);
  });

  it('retryWebhook с ответом pending не показывает подтверждённый отказ', async () => {
    const ctx = setup({
      initial: pendingState(BOT_A),
      overrides: { retryWebhook: vi.fn(async () => pendingState(BOT_A)) },
    });
    await ctx.controller.retryWebhook();
    const snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBeNull();
    expect(snap.error).toBeNull();
    expect(snap.notice).toBe(MSG_PENDING_UNCONFIRMED);
    expect(ctx.toasts).toHaveLength(0);
    expect(ctx.deps.onState).toHaveBeenCalledWith(pendingState(BOT_A));
  });

  it('retryWebhook timeout + failed refetch не выводит ложный вердикт о webhook', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: {
        retryWebhook: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => null),
      },
    });
    await ctx.controller.retryWebhook();
    const snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBeNull();
    expect(snap.error).toBe(MSG_TIMEOUT_RETRY_REFRESH_FAILED);
    expect(ctx.toasts).toContainEqual(['error', MSG_TIMEOUT_RETRY_REFRESH_FAILED]);
  });

  it('verifyWebhook обновляет состояние и сообщает об ошибке webhook', async () => {
    const errorState = connectedState(BOT_A, {
      status: 'webhook_error',
      is_active: false,
      webhook: {
        status: 'not_configured',
        configured_at: null,
        last_error: 'Webhook не настроен в Telegram.',
        verified_at: null,
        verified: false,
        cleanup_pending: false,
      },
    });
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: { verifyWebhook: vi.fn(async () => errorState) },
    });
    await ctx.controller.verifyWebhook();
    expect(ctx.deps.onState).toHaveBeenCalledWith(errorState);
    expect(ctx.toasts).toContainEqual([
      'error',
      'Webhook не настроен в Telegram.',
    ]);
  });

  it('verifyWebhook при сетевой ошибке показывает безопасный текст', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: {
        verifyWebhook: vi.fn(async () => {
          throw new Error('Telegram временно недоступен.');
        }),
      },
    });
    await ctx.controller.verifyWebhook();
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).toBe('Telegram временно недоступен.');
    expect(snap.busy).toBeNull();
  });
});

describe('TelegramDialogController - cancel pending', () => {
  it('отменяет зависшую замену и сохраняет прежнего бота', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A, {
        pending_operation: 'replace',
      }),
    });
    await ctx.controller.cancelPending();
    expect(ctx.deps.cancelPending).toHaveBeenCalled();
    expect(ctx.deps.onState).toHaveBeenCalled();
    const snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBeNull();
    expect(snap.notice).toContain('Незавершённая замена отменена');
    expect(ctx.toasts).toContainEqual([
      'success',
      'Незавершённая замена отменена. Прежний бот остался подключён.',
    ]);
  });

  it('ошибка отмены показывает безопасный текст ошибки', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A, { pending_operation: 'replace' }),
      overrides: {
        cancelPending: vi.fn(async () => {
          throw new Error('Не удалось отменить');
        }),
      },
    });
    await ctx.controller.cancelPending();
    const snap = ctx.controller.getSnapshot();
    expect(snap.busy).toBeNull();
    expect(snap.error).toBe('Не удалось отменить');
  });
});

describe('TelegramDialogController - disconnect', () => {
  it('требует подтверждения; отмена не вызывает API', async () => {
    const ctx = setup({ initial: connectedState(BOT_A) });
    ctx.controller.requestDisconnect();
    expect(ctx.controller.getSnapshot().confirmDisconnect).toBe(true);
    ctx.controller.cancelDisconnect();
    expect(ctx.controller.getSnapshot().confirmDisconnect).toBe(false);
    expect(ctx.deps.disconnect).not.toHaveBeenCalled();
  });

  it('подтверждённое отключение обновляет состояние и очищает форму', async () => {
    const ctx = await verifiedController({ initial: connectedState(BOT_A) });
    ctx.controller.requestDisconnect();
    await ctx.controller.confirmDisconnectAction();
    expect(ctx.deps.disconnect).toHaveBeenCalled();
    expect(ctx.deps.onState).toHaveBeenCalledWith(notConnectedState());
    const snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.confirmDisconnect).toBe(false);
    expect(ctx.toasts).toContainEqual(['success', 'Telegram-бот отключён']);
  });

  it('ошибка отключения сохраняет состояние и показывает ошибку', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: {
        disconnect: vi.fn(async () => {
          throw new Error('Не удалось снять webhook: Telegram не ответил вовремя.');
        }),
      },
    });
    ctx.controller.requestDisconnect();
    await ctx.controller.confirmDisconnectAction();
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).toContain('Не удалось снять webhook');
    expect(snap.busy).toBeNull();
    expect(ctx.deps.fetchConnectionState).toHaveBeenCalled();
  });

  it('таймаут отключения: если бот отключён по факту — успех, если нет — честная ошибка', async () => {
    const active = connectedState(BOT_A);
    const ctxActive = setup({
      initial: active,
      overrides: {
        disconnect: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => active),
      },
    });
    ctxActive.controller.requestDisconnect();
    await ctxActive.controller.confirmDisconnectAction();
    expect(ctxActive.controller.getSnapshot().error).toBe(
      MSG_TIMEOUT_DISCONNECT_ACTIVE
    );

    const ctxDone = setup({
      initial: active,
      overrides: {
        disconnect: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => notConnectedState()),
      },
    });
    ctxDone.controller.requestDisconnect();
    await ctxDone.controller.confirmDisconnectAction();
    expect(ctxDone.controller.getSnapshot().error).toBeNull();
    expect(ctxDone.toasts).toContainEqual(['success', 'Telegram-бот отключён']);
  });

  it('таймаут отключения + failed refetch: не утверждает, что бот всё ещё подключён', async () => {
    const ctx = setup({
      initial: connectedState(BOT_A),
      overrides: {
        disconnect: vi.fn(async () => {
          throw new Error('timeout');
        }),
        isUncertainError: () => true,
        fetchConnectionState: vi.fn(async () => null),
      },
    });
    ctx.controller.requestDisconnect();
    await ctx.controller.confirmDisconnectAction();
    const snap = ctx.controller.getSnapshot();
    expect(snap.error).toBe(MSG_TIMEOUT_DISCONNECT_REFRESH_FAILED);
    expect(snap.error).not.toBe(MSG_TIMEOUT_DISCONNECT_ACTIVE);
    expect(ctx.toasts).not.toContainEqual(['success', 'Telegram-бот отключён']);
  });
});

describe('TelegramDialogController — context/tenant switches', () => {
  it('смена tenant/агента во время запроса отменяет запрос и стирает токен', async () => {
    const pending = deferred<TelegramTokenCheck>();
    const ctx = setup({
      overrides: { checkToken: vi.fn(() => pending.promise) },
    });
    ctx.controller.setToken(TOKEN_A);
    const promise = ctx.controller.check();
    expect(ctx.controller.getSnapshot().busy).toBe('check');
    expect(ctx.controller.handleContextChange('agent-2', 'tenant-2')).toBe(true);
    let snap = ctx.controller.getSnapshot();
    expect(snap.hasToken).toBe(false);
    expect(snap.busy).toBeNull();
    expect(ctx.controller.handleContextChange('agent-2', 'tenant-2')).toBe(false);

    pending.resolve(checkResult(BOT_A));
    await promise;
    snap = ctx.controller.getSnapshot();
    expect(snap.verified).toBe(false);
    expect(snap.error).toBeNull();
  });

  it('dispose очищает токен и игнорирует завершившиеся позже запросы', async () => {
    const pending = deferred<TelegramConnectionState>();
    const ctx = await verifiedController({
      initial: connectedState(BOT_A),
      token: TOKEN_A,
    });
    // Проверка уже прошла; теперь подменяем connect на отложенный промис.
    (ctx.deps.connectToken as ReturnType<typeof vi.fn>).mockImplementation(
      () => pending.promise
    );
    const savePromise = ctx.controller.save();
    expect(ctx.controller.getSnapshot().busy).toBe('connect');
    ctx.controller.dispose();
    expect(ctx.controller.getSnapshot().hasToken).toBe(false);
    pending.resolve(connectedState(BOT_B));
    await savePromise;
    expect(ctx.deps.onState).not.toHaveBeenCalled();
    expect(ctx.toasts.length).toBe(0);
  });
});
