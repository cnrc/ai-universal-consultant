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
    return {
      tone: 'success',
      title: 'Бот подключён, webhook подтверждён Telegram.',
      detail: state.webhook.cleanup_pending
        ? 'Снятие webhook прежнего бота будет повторено автоматически.'
        : null,
    };
  }
  if (state.status === 'legacy_unverified') {
    if (state.is_active) {
      return {
        tone: 'warning',
        title: 'Старое подключение: состояние webhook не проверено.',
        detail:
          'Токен и настройки сохранены из прежней установки. Нажмите «Проверить состояние webhook», чтобы подтвердить работу.',
      };
    }
    return {
      tone: 'neutral',
      title: 'Старое подключение неактивно.',
      detail:
        'Состояние webhook не проверено. Можно проверить состояние, настроить webhook заново или заменить токен.',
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
