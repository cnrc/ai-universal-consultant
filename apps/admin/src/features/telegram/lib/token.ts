/**
 * Предварительная проверка формата Bot Token в браузере (чтобы не ходить на
 * сервер с очевидным мусором). Окончательная проверка — на backend (getMe).
 * Формат совпадает с backend: «<числовой id>:<20–100 символов [A-Za-z0-9_-]>».
 */
const TOKEN_RE = /^\d{3,20}:[A-Za-z0-9_-]{20,100}$/;

export function normalizeBotToken(value: string): string {
  return value.trim();
}

export function isBotTokenFormatValid(value: string): boolean {
  return TOKEN_RE.test(normalizeBotToken(value));
}

/** Публичная часть токена (id бота) — всё, что можно показывать. */
export function maskBotToken(value: string): string {
  const id = normalizeBotToken(value).split(':')[0] ?? '';
  return `${id}:••••••••••••`;
}
