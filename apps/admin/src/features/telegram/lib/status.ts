import type { TelegramConnectionState } from '../api/telegram-api';

export type TelegramStatusTone = 'success' | 'warning' | 'error' | 'neutral';

export interface TelegramStatusDescription {
  tone: TelegramStatusTone;
  title: string;
  detail: string | null;
}

/** Человекочитаемое описание состояния подключения (без секретов). */
export function describeTelegramStatus(
  state: TelegramConnectionState
): TelegramStatusDescription {
  if (state.status === 'active') {
    const details: string[] = [];
    const secretUnverified = state.webhook.signature_verified === false;
    if (secretUnverified) {
      details.push(
        'Проверка подтверждает только URL webhook: секрет через getWebhookInfo не проверяется. Если клиенты не получают ответы, повторите настройку webhook.'
      );
    }
    if (state.webhook.cleanup_pending) {
      details.push('Снятие webhook прежнего бота будет повторено автоматически.');
    }
    return {
      tone: secretUnverified ? 'warning' : 'success',
      title: secretUnverified
        ? 'Бот подключён, адрес webhook подтверждён Telegram.'
        : 'Бот подключён, webhook подтверждён Telegram.',
      detail: details.length > 0 ? details.join(' ') : null,
    };
  }
  if (state.status === 'legacy_unverified') {
    return {
      tone: 'warning',
      title: 'Старое подключение отключено — требуется переподключение.',
      detail:
        'Старые legacy-подключения не используются. Введите Bot Token заново и подключите бота через админ-панель.',
    };
  }
  if (state.status === 'pending') {
    return {
      tone: 'warning',
      title: 'Настройка подключения не завершена.',
      detail:
        'Проверьте фактическое состояние webhook в Telegram или повторите настройку.',
    };
  }
  if (state.status === 'not_connected') {
    return {
      tone: 'neutral',
      title: 'Telegram-бот не подключён.',
      detail: null,
    };
  }
  return {
    tone: 'error',
    title:
      state.webhook.status === 'not_configured'
        ? 'Webhook не настроен — бот пока не получает сообщения.'
        : 'Webhook не настроен или не подтверждён — бот пока не получает сообщения.',
    detail: state.webhook.last_error,
  };
}
