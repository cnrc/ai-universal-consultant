import { apiClient } from '@/api/client';

export interface Organization {
  id: string;
  name: string;
  description: string;
  status: 'active' | 'archived';
  created_at: string;
  agents_count?: number | null;
  agentsCount?: number;
}

export interface FirstManagerDto {
  full_name: string;
  email: string;
  telegram_username?: string;
}

export interface CreateOrganizationDto {
  name: string;
  description?: string;
  status?: 'active' | 'archived';
  first_manager: FirstManagerDto;
}

/** Ответ на создание организации: организация + первый Manager + invite. */
export interface CreatedOrganization extends Organization {
  first_manager: import('@/features/managers/api/managers-api').Manager;
  invite: import('@/features/managers/api/managers-api').Invite;
}

export interface UpdateOrganizationDto {
  name?: string;
  description?: string;
  status?: 'active' | 'archived';
}

export const organizationsApi = {
  getAll: (signal?: AbortSignal) => apiClient<Organization[]>('/customers/', { signal }),
  getById: (id: string, signal?: AbortSignal) => apiClient<Organization>(`/customers/${id}`, { signal }),
  getAgentsCount: (id: string, signal?: AbortSignal) =>
    apiClient<{ count: number }>(`/customers/${id}/agents-count`, { signal }),
  create: (data: CreateOrganizationDto) =>
    apiClient<CreatedOrganization>('/customers/', {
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
  getMyOrganization: (signal?: AbortSignal) => apiClient<Organization>('/customers/me', { signal }),
};