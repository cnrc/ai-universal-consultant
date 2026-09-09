
import { apiClient } from '@/api/client';

export interface Lead {
  id: string;
  customer_id: string;
  external_id: string;
  name?: string;
  phone?: string;
  email?: string;
  created_at: string;
  updated_at: string;
}

export interface DialogMessage {
  id: string;
  customer_id: string;
  dialog_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  created_at: string;
  updated_at: string;
}

export interface Dialog {
  id: string;
  customer_id: string;
  agent_id: string;
  lead_id: string;
  platform: string;
  status: 'active' | 'closed' | 'escalated';
  created_at: string;
  updated_at: string;
  lead?: Lead;
  agent_name?: string;
}

export interface DialogDetail extends Dialog {
  messages: DialogMessage[];
  lead: Lead;
}

export interface DialogListResponse {
  items: Dialog[];
  total: number;
}

export interface GetDialogsParams {
  skip?: number;
  limit?: number;
  status?: 'active' | 'closed' | 'escalated' | string;
}

export const chatsApi = {
  getDialogs: (params: GetDialogsParams = {}, signal?: AbortSignal) => {
    const searchParams = new URLSearchParams();
    
    if (params.skip !== undefined) {
      searchParams.append('skip', String(params.skip));
    }
    if (params.limit !== undefined) {
      searchParams.append('limit', String(params.limit));
    }
    if (params.status) {
      searchParams.append('status', params.status);
    }

    const queryString = searchParams.toString();
    const endpoint = queryString ? `/dialogs/?${queryString}` : '/dialogs/';
    
    return apiClient<DialogListResponse>(endpoint, { signal });
  },

  getDialog: (id: string, signal?: AbortSignal) => apiClient<DialogDetail>(`/dialogs/${id}`, { signal }),

  getMessages: (dialogId: string, signal?: AbortSignal) =>
    apiClient<DialogMessage[]>(`/dialogs/${dialogId}/messages`, { signal }),
};