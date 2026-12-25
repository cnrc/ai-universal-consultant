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

/**
 * Классифицирует состояние после изменяющей операции относительно прежнего.
 * `pending` — это сохранённое намерение, а НЕ подтверждённое подключение;
 * `webhook_error` — подтверждённая ошибка; `legacy_unverified` — непроверенное
 * состояние. Только `active` с реальными изменениями считается `applied`.
 */
export function classifyConnectionMutation(
  previous: TelegramConnectionState | null | undefined,
  current: TelegramConnectionState | null | undefined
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
  if (!previous || previous.status !== 'active') return 'applied';
  const changed =
    previous.bot?.bot_id !== current.bot?.bot_id ||
    previous.verified_at !== current.verified_at ||
    previous.webhook.status !== current.webhook.status ||
    previous.webhook.verified_at !== current.webhook.verified_at ||
    previous.webhook.configured_at !== current.webhook.configured_at;
  return changed ? 'applied' : 'unchanged';
}
