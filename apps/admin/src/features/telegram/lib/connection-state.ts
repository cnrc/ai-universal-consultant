import type { TelegramConnectionState } from '../api/telegram-api';

export interface RefetchResultLike {
  data?: TelegramConnectionState | null;
  status?: string;
  isError?: boolean;
  isSuccess?: boolean;
}

/**
 * Возвращает состояние только при успешном refetch.
 *
 * React Query при ошибке refetch сохраняет предыдущие cached `data`, поэтому
 * просто `result.data ?? null` может вернуть старое состояние (например,
 * not_connected) как будто это подтверждённый сервером результат.
 */
export function readRefetchedConnectionState(
  result: RefetchResultLike | null | undefined
): TelegramConnectionState | null {
  if (!result) return null;
  if (result.status !== 'success' || result.isError === true || result.isSuccess === false) {
    return null;
  }
  return result.data ?? null;
}

export type ConnectionMutationOutcome =
  | 'applied'
  | 'pending'
  | 'failed'
  | 'unverified'
  | 'not_connected'
  | 'unchanged';

export interface MutationExpectation {
  /**
   * Telegram bot id из проверенного токена. `null` — проверки не было, тогда
   * ни одно состояние не считается подтверждением операции.
   */
  botId: number | null;
  /**
   * Идентификатор конкретной операции подключения, отправленный с запросом.
   * После timeout только совпадение connection_operation_id подтверждает, что
   * применена именно эта операция (а не переподключение того же бота другим
   * администратором).
   */
  operationId?: string | null;
}

/**
 * Классифицирует состояние после изменяющей операции относительно прежнего и
 * ожидаемого бота. `pending` — это сохранённое намерение, а НЕ подтверждённое
 * подключение; `webhook_error` — подтверждённая ошибка; `legacy_unverified` —
 * непроверенное состояние.
 *
 * `applied` только для `active` с ожидаемым ботом, и только если бот поменялся
 * или обновлено verified_at самого подключения. Изменение webhook.verified_at
 * (например, проверку webhook сделал другой администратор) не считается: оно
 * не говорит, какой бот сейчас подключён. Активный чужой бот — `unverified`.
 */
export function classifyConnectionMutation(
  previous: TelegramConnectionState | null | undefined,
  current: TelegramConnectionState | null | undefined,
  expected: MutationExpectation
): ConnectionMutationOutcome {
  if (!current) return 'unverified';
  if (current.status === 'pending') return 'pending';
  if (current.status === 'webhook_error') return 'failed';
  if (current.status === 'legacy_unverified') return 'unverified';
  if (current.status === 'not_connected') {
    return previous && previous.status !== 'not_connected'
      ? 'not_connected'
      : 'unchanged';
  }
  // current.status === 'active'
  if (expected.botId === null || current.bot?.bot_id !== expected.botId) {
    return 'unverified';
  }
  if (expected.operationId != null) {
    if (current.connection_operation_id !== expected.operationId) {
      return 'unverified';
    }
    if (
      previous &&
      previous.status === 'active' &&
      previous.bot?.bot_id === expected.botId &&
      previous.connection_operation_id === expected.operationId &&
      previous.verified_at === current.verified_at
    ) {
      return 'unchanged';
    }
    return 'applied';
  }
  if (
    !previous ||
    previous.status !== 'active' ||
    previous.bot?.bot_id !== expected.botId
  ) {
    return 'applied';
  }
  // Без operation_id нельзя подтвердить перевыпуск токена того же бота по
  // одному лишь изменению verified_at: его мог выполнить другой администратор.
  return previous.verified_at !== current.verified_at ? 'unverified' : 'unchanged';
}
