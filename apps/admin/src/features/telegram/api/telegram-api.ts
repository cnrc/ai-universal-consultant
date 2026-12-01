import { apiClient } from '@/api/client';

/**
 * Bot Token передаётся ТОЛЬКО в теле запроса и никогда не попадает в URL/query.
 * Ответы содержат masked state — полного токена и webhook secret в них нет.
 */

export type TelegramConnectionStatus = 'not_connected' | 'active' | 'webhook_error';
export type TelegramWebhookStatus = 'not_configured' | 'configured' | 'error';

export interface TelegramBotInfo {
  bot_id: number;
  username: string | null;
  first_name: string;
}

export interface TelegramWebhookState {
  status: TelegramWebhookStatus;
  configured_at: string | null;
  last_error: string | null;
}

export interface TelegramConnectionState {
  agent_id: string;
  status: TelegramConnectionStatus;
  is_active: boolean;
  bot: TelegramBotInfo | null;
  token_masked: string | null;
  verified_at: string | null;
  webhook: TelegramWebhookState;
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

  checkToken: (agentId: string, botToken: string) =>
    apiClient<TelegramTokenCheck>(`${base(agentId)}/check`, {
      method: 'POST',
      body: JSON.stringify({ bot_token: botToken }),
    }),

  connect: (agentId: string, botToken: string) =>
    apiClient<TelegramConnectionState>(base(agentId), {
      method: 'PUT',
      body: JSON.stringify({ bot_token: botToken }),
    }),

  retryWebhook: (agentId: string) =>
    apiClient<TelegramConnectionState>(`${base(agentId)}/webhook`, { method: 'POST' }),

  disconnect: (agentId: string) =>
    apiClient<TelegramConnectionState>(base(agentId), { method: 'DELETE' }),
};
