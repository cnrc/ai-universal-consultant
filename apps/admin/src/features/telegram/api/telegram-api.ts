import { apiClient } from '@/api/client';

/**
 * Bot Token передаётся ТОЛЬКО в теле запроса и никогда не попадает в URL/query.
 * Ответы содержат masked state — полного токена и webhook secret в них нет.
 */

export type TelegramConnectionStatus =
  | 'not_connected'
  | 'active'
  | 'webhook_error'
  | 'legacy_unverified'
  | 'pending';
export type TelegramWebhookStatus =
  | 'not_configured'
  | 'pending'
  | 'configured'
  | 'error'
  | 'legacy_unverified';

export interface TelegramBotInfo {
  bot_id: number;
  username: string | null;
  first_name: string;
}

export interface TelegramWebhookState {
  status: TelegramWebhookStatus;
  configured_at: string | null;
  last_error: string | null;
  verified_at?: string | null;
  verified?: boolean;
  signature_verified_at?: string | null;
  signature_verified?: boolean;
  cleanup_pending?: boolean;
}

export interface TelegramConnectionState {
  agent_id: string;
  status: TelegramConnectionStatus;
  is_active: boolean;
  bot: TelegramBotInfo | null;
  token_masked: string | null;
  verified_at: string | null;
  webhook: TelegramWebhookState;
  connection_operation_id?: string | null;
  pending_operation?: string | null;
  last_error?: string | null;
}

export interface TelegramTokenCheck {
  valid: boolean;
  bot: TelegramBotInfo;
  already_connected_to_this_agent: boolean;
}

const base = (agentId: string) => `/telegram/agents/${agentId}/connection`;

export const telegramApi = {
  getState: (agentId: string, signal?: AbortSignal) =>
    apiClient<TelegramConnectionState>(base(agentId), { signal }),

  checkToken: (agentId: string, botToken: string, signal?: AbortSignal) =>
    apiClient<TelegramTokenCheck>(`${base(agentId)}/check`, {
      method: 'POST',
      body: JSON.stringify({ bot_token: botToken }),
      signal,
    }),

  connect: (
    agentId: string,
    botToken: string,
    signal?: AbortSignal,
    operationId?: string
  ) =>
    apiClient<TelegramConnectionState>(base(agentId), {
      method: 'PUT',
      body: JSON.stringify({
        bot_token: botToken,
        ...(operationId ? { operation_id: operationId } : {}),
      }),
      signal,
    }),

  retryWebhook: (agentId: string, signal?: AbortSignal) =>
    apiClient<TelegramConnectionState>(`${base(agentId)}/webhook`, {
      method: 'POST',
      signal,
    }),

  verifyWebhook: (agentId: string, signal?: AbortSignal) =>
    apiClient<TelegramConnectionState>(`${base(agentId)}/webhook/verify`, {
      method: 'POST',
      signal,
    }),

  disconnect: (agentId: string, signal?: AbortSignal) =>
    apiClient<TelegramConnectionState>(base(agentId), {
      method: 'DELETE',
      signal,
    }),

  cancelPending: (agentId: string, signal?: AbortSignal) =>
    apiClient<TelegramConnectionState>(`${base(agentId)}/pending/cancel`, {
      method: 'POST',
      signal,
    }),
};
