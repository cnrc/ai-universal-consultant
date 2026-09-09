import { apiClient } from '@/api/client';

export interface LLMProvider {
  id: string;
  provider_type: string;
  model_name: string;
  settings: {
    temperature: number;
    max_tokens?: number;
    top_p?: number;
  };
  organization_id: string;
  organization_name?: string;
  created_at: string;
  updated_at: string;
}

export interface CreateLLMProviderDto {
  provider_type: string;
  model_name: string;
  api_key_plaintext: string;
  settings?: {
    temperature?: number;
    max_tokens?: number;
    top_p?: number;
  };
}

export interface UpdateLLMProviderDto {
  model_name?: string;
  api_key_plaintext?: string;
  settings?: {
    temperature?: number;
    max_tokens?: number;
    top_p?: number;
  };
}

export interface SupportedProviderType {
  value: string;
  label: string;
}

export const llmApi = {
  getAll: (signal?: AbortSignal) => apiClient<LLMProvider[]>('/llm-provider-configs/', { signal }),
  getById: (id: string, signal?: AbortSignal) => apiClient<LLMProvider>(`/llm-provider-configs/${id}`, { signal }),
  getSupportedTypes: (signal?: AbortSignal) => apiClient<SupportedProviderType[]>('/llm-provider-configs/supported-types', { signal }),
  create: (data: CreateLLMProviderDto) =>
    apiClient<LLMProvider>('/llm-provider-configs/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  update: (id: string, data: UpdateLLMProviderDto) =>
    apiClient<LLMProvider>(`/llm-provider-configs/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  delete: (id: string) =>
    apiClient<void>(`/llm-provider-configs/${id}`, {
      method: 'DELETE',
    }),
};
