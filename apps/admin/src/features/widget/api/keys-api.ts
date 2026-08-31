
import { apiClient } from '@/api/client';

export interface ApiKey {
  id: string;
  customer_id: string;
  public_id: string;
  agent_id: string;
  name: string;
}

export interface ApiKeyCreated {
  id: string;
  customer_id: string;
  public_id: string;
  agent_id: string;
  name: string;
  api_key: string;
}

export interface CreateKeyDto {
  agent_id: string;
  name: string;
}

export interface Domain {
  id: string;
  customer_id: string;
  api_key_id: string;
  domain_name: string;
}

export interface CreateDomainDto {
  api_key_id: string;
  domain_name: string;
}

export interface UpdateDomainDto {
  domain_name: string;
}

export const keysApi = {
  // API Keys
  create: (data: CreateKeyDto) =>
    apiClient<ApiKeyCreated>('/widget-access/keys', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  
  getAll: (signal?: AbortSignal) => apiClient<ApiKey[]>('/widget-access/keys', { signal }),
  
  rotate: (id: string) =>
    apiClient<ApiKeyCreated>(`/widget-access/keys/${id}/rotate`, {
      method: 'POST',
    }),
  
  delete: (id: string) =>
    apiClient<void>(`/widget-access/keys/${id}`, {
      method: 'DELETE',
    }),
  
  // Domains
  addDomain: (data: CreateDomainDto) =>
    apiClient<Domain>('/widget-access/domains', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  
  getDomains: (keyId: string, signal?: AbortSignal) =>
    apiClient<Domain[]>(`/widget-access/domains/by-key/${keyId}`, { signal }),
  
  updateDomain: (id: string, data: UpdateDomainDto) =>
    apiClient<Domain>(`/widget-access/domains/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  
  deleteDomain: (id: string) =>
    apiClient<void>(`/widget-access/domains/${id}`, {
      method: 'DELETE',
    }),
};