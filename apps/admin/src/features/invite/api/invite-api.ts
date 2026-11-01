import { apiClient } from '@/api/client';

export const inviteApi = {
  accept: (token: string, password: string) =>
    apiClient<{ detail: string }>('/auth/invite/accept', {
      method: 'POST',
      body: JSON.stringify({ token, password }),
    }),
};
