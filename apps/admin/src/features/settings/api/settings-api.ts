import { apiClient } from '@/api/client';
import type { Organization } from '@/features/organizations/api/organizations-api';

export type SettingsOrganization = Organization;

export interface UpdateOrganizationData {
  name?: string;
  description?: string;
  status?: 'active' | 'archived';
}

export const settingsApi = {
  getOrganization: (id: string, signal?: AbortSignal) => 
    apiClient<Organization>(`/customers/${id}`, { signal }),
  
  updateOrganization: (id: string, data: UpdateOrganizationData) =>
    apiClient<Organization>(`/customers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  archiveOrganization: (id: string) =>
    apiClient<Organization>(`/customers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: 'archived' }),
    }),
  
  deleteOrganization: (id: string) =>
    apiClient<void>(`/customers/${id}`, {
      method: 'DELETE',
    }),
};