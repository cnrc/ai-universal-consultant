import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { settingsApi } from '../api/settings-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';

export interface UserProfile {
  id: string;
  name: string;
  email: string;
  role: 'admin' | 'manager';
  roleLabel: string;
  organizationId: string;
  organizationName: string;
  avatar: string;
}

export interface OrganizationSettings {
  id: string;
  name: string;
  description: string;
  status: 'active' | 'archived';
  createdAt: string;
}

export interface TechnicalInfo {
  apiBaseUrl: string;
  status: 'connected' | 'disconnected';
  frontendVersion: string;
  backendVersion: string;
}

export const SETTINGS_QUERY_KEY = ['settings'];

export function useSettings() {
  const queryClient = useQueryClient();
  const { user: authUser } = useAuth();
  const { currentTenantId } = useTenant();

  const organizationQuery = useQuery({
    queryKey: [...SETTINGS_QUERY_KEY, 'organization', currentTenantId],
    queryFn: ({ signal }) => {
      if (currentTenantId) {
        return settingsApi.getOrganization(currentTenantId, signal);
      }
      return null;
    },
    enabled: !!currentTenantId,
  });

  const updateOrganization = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof settingsApi.updateOrganization>[1] }) =>
      settingsApi.updateOrganization(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...SETTINGS_QUERY_KEY, 'organization'] });
      queryClient.invalidateQueries({ queryKey: ['current-organization'] });
    },
  });

  const archiveOrganization = useMutation({
    mutationFn: settingsApi.archiveOrganization,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...SETTINGS_QUERY_KEY, 'organization'] });
      queryClient.invalidateQueries({ queryKey: ['current-organization'] });
    },
  });

  const deleteOrganization = useMutation({
    mutationFn: settingsApi.deleteOrganization,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['organizations'] });
      queryClient.invalidateQueries({ queryKey: [...SETTINGS_QUERY_KEY, 'organization'] });
    },
  });

  const orgData = organizationQuery.data;
  const isLoading = organizationQuery.isLoading;
  const isError = organizationQuery.isError;

  const user: UserProfile = {
    id: authUser?.id || '',
    name: authUser?.email?.split('@')[0] || 'Пользователь',
    email: authUser?.email || '',
    role: authUser?.role || 'manager',
    roleLabel: authUser?.role === 'admin' ? 'Администратор' : 'Менеджер',
    organizationId: currentTenantId || authUser?.customer_id || '',
    organizationName: orgData?.name || 'Организация',
    avatar: (authUser?.email?.split('@')[0] || 'Пользователь').charAt(0).toUpperCase(),
  };

  const organization: OrganizationSettings = orgData ? {
    id: orgData.id,
    name: orgData.name,
    description: orgData.description,
    status: orgData.status,
    createdAt: orgData.created_at,
  } : {
    id: '',
    name: 'Организация не выбрана',
    description: '',
    status: 'archived',
    createdAt: '',
  };

  const technical: TechnicalInfo = {
    apiBaseUrl: process.env.NEXT_PUBLIC_API_URL || '/api/v1',
    status: 'connected',
    frontendVersion: process.env.NEXT_PUBLIC_APP_VERSION || 'dev',
    backendVersion: 'v1',
  };

  return {
    user,
    organization,
    technical,
    isLoading,
    isError,
    refetch: organizationQuery.refetch,
    updateOrganization,
    archiveOrganization,
    deleteOrganization,
    isUpdating: updateOrganization.isPending,
    isArchiving: archiveOrganization.isPending,
    isDeleting: deleteOrganization.isPending,
  };
}
