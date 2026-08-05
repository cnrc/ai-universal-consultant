import { apiClient } from '@/api/client';

export interface Organization {
  id: string;
  name: string;
  description: string;
  status: 'active' | 'archived';
  created_at: string;
  agentsCount?: number;
}

export interface CreateOrganizationDto {
  name: string;
  description?: string;
  status?: 'active' | 'archived';
}

export interface UpdateOrganizationDto {
  name?: string;
  description?: string;
  status?: 'active' | 'archived';
}

export const organizationsApi = {
  getAll: () => apiClient<Organization[]>('/customers/'),
  getById: (id: string) => apiClient<Organization>(`/customers/${id}`),
  getAgentsCount: (id: string) => 
    apiClient<{ count: number }>(`/customers/${id}/agents-count`),
  create: (data: CreateOrganizationDto) =>
    apiClient<Organization>('/customers/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  update: (id: string, data: UpdateOrganizationDto) =>
    apiClient<Organization>(`/customers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  delete: (id: string) =>
    apiClient<void>(`/customers/${id}`, {
      method: 'DELETE',
    }),
  getMyOrganization: () => apiClient<Organization>('/customers/me'),
};