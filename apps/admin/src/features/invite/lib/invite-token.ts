/**
 * Достаёт токен приглашения из фрагмента URL (`#token=...`).
 *
 * Токен передаётся во фрагменте, а не в query: фрагмент не уходит на сервер,
 * поэтому не попадает в access-логи и заголовок Referer.
 */
export function extractInviteToken(hash: string): string | null {
  const params = new URLSearchParams(hash.startsWith('#') ? hash.slice(1) : hash);
  const token = params.get('token');
  return token && token.trim() !== '' ? token : null;
}
