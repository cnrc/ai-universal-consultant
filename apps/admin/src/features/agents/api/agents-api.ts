import { apiClient } from '@/api/client';

export interface Agent {
  id: string;
  customer_id: string;
  provider_config_id?: string;
  prompt_template_id?: string;
  name: string;
  is_active: boolean;
  tone_of_voice?: string;
  created_at: string;
  updated_at: string;
}

export interface CreateAgentDto {
  name: string;
  provider_config_id?: string | null;
  prompt_template_id?: string | null;
  tone_of_voice?: string | null;
  is_active?: boolean;
  organization_id?: string; 
}

export interface UpdateAgentDto {
  name?: string;
  provider_config_id?: string | null;
  prompt_template_id?: string | null;
  tone_of_voice?: string | null;
  is_active?: boolean;
}

export const agentsApi = {
  getAll: (url?: string, signal?: AbortSignal) => apiClient<Agent[]>(url || '/agents/', { signal }),
  getById: (id: string, signal?: AbortSignal) => apiClient<Agent>(`/agents/${id}`, { signal }),
  create: (data: CreateAgentDto) =>
    apiClient<Agent>('/agents/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  update: (id: string, data: UpdateAgentDto) =>
    apiClient<Agent>(`/agents/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  delete: (id: string) =>
    apiClient<void>(`/agents/${id}`, {
      method: 'DELETE',
    }),
};