import { apiClient } from '@/api/client';

export type ManagerStatus = 'invited' | 'active' | 'disabled';
export type TelegramLinkStatus = 'unlinked' | 'pending' | 'linked';
export type ManagerRole = 'admin' | 'manager';

export interface Manager {
  id: string;
  customer_id: string;
  email: string;
  full_name: string | null;
  role: ManagerRole;
  status: ManagerStatus;
  telegram_username: string | null;
  telegram_link_status: TelegramLinkStatus;
  telegram_linked_at: string | null;
  last_login: string | null;
  created_at: string;
  updated_at: string;
}

/** Ссылка-приглашение. Приходит только при выдаче/повторе — потом её не восстановить. */
export interface Invite {
  invite_url: string;
  expires_at: string;
}

export interface ManagerWithInvite {
  manager: Manager;
  invite: Invite;
}

export interface InviteManagerDto {
  full_name: string;
  email: string;
  telegram_username?: string;
}

export interface UpdateManagerDto {
  full_name?: string;
  /** null очищает Telegram-контакт. */
  telegram_username?: string | null;
}

export const managersApi = {
  list: (signal?: AbortSignal) => apiClient<Manager[]>('/managers/', { signal }),
  invite: (data: InviteManagerDto) =>
    apiClient<ManagerWithInvite>('/managers/invite', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  resendInvite: (id: string) =>
    apiClient<ManagerWithInvite>(`/managers/${id}/resend-invite`, { method: 'POST' }),
  update: (id: string, data: UpdateManagerDto) =>
    apiClient<Manager>(`/managers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  disable: (id: string) => apiClient<Manager>(`/managers/${id}/disable`, { method: 'POST' }),
  enable: (id: string) => apiClient<Manager>(`/managers/${id}/enable`, { method: 'POST' }),
  changeRole: (id: string, role: ManagerRole) =>
    apiClient<Manager>(`/managers/${id}/role`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    }),
};
