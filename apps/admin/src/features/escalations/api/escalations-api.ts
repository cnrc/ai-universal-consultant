import { apiClient } from '@/api/client';

export interface EscalationEvent {
  id: string;
  customer_id: string;
  dialog_id: string;
  lead_id: string;
  agent_id: string;
  reason?: string;
  status: 'open' | 'in_progress' | 'resolved' | 'cancelled';
  resolved_at?: string;
  resolved_by_user_id?: string;
  resolution_notes?: string;
  created_at: string;
  updated_at: string;
}

export interface EscalationListResponse {
  escalations: EscalationEvent[];
  total: number;
  skip: number;
  limit: number;
}

export interface GetEscalationsParams {
  status?: 'open' | 'in_progress' | 'resolved' | 'cancelled' | string;
  skip?: number;
  limit?: number;
}

export const escalationsApi = {
  getEscalations: (params: GetEscalationsParams = {}, signal?: AbortSignal) => {
    const searchParams = new URLSearchParams();

    if (params.status) {
      searchParams.append('status', params.status);
    }
    if (params.skip !== undefined) {
      searchParams.append('skip', String(params.skip));
    }
    if (params.limit !== undefined) {
      searchParams.append('limit', String(params.limit));
    }

    const queryString = searchParams.toString();
    const endpoint = queryString ? `/escalations/?${queryString}` : '/escalations/';

    return apiClient<EscalationListResponse>(endpoint, { signal });
  },

  getEscalation: (id: string) => apiClient<EscalationEvent>(`/escalations/${id}`),

  resolveEscalation: (id: string, notes?: string) =>
    apiClient<EscalationEvent>(`/escalations/${id}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ resolution_notes: notes }),
    }),
};