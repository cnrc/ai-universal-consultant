import { apiClient } from '@/api/client';

export interface PromptTemplate {
  id: string;
  customer_id: string;
  name: string;
  template_text: string;
  created_at: string;
  updated_at: string;
}

export interface CreatePromptDto {
  name: string;
  template_text: string;
  organization_id?: string;
}

export interface UpdatePromptDto {
  name?: string;
  template_text?: string;
}

export const promptsApi = {
  getAll: (url?: string, signal?: AbortSignal) => apiClient<PromptTemplate[]>(url || '/prompt-templates/', { signal }),
  getById: (id: string, signal?: AbortSignal) => apiClient<PromptTemplate>(`/prompt-templates/${id}`, { signal }),
  create: (data: CreatePromptDto) =>
    apiClient<PromptTemplate>('/prompt-templates/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  update: (id: string, data: UpdatePromptDto) =>
    apiClient<PromptTemplate>(`/prompt-templates/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  delete: (id: string) =>
    apiClient<void>(`/prompt-templates/${id}`, {
      method: 'DELETE',
    }),
};