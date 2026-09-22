import { useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { settingsApi } from '../api/settings-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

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
    queryKey: queryKeys.organizations.detail(currentTenantId),
    queryFn: ({ signal }) => {
      if (currentTenantId) {
        return settingsApi.getOrganization(currentTenantId, signal);
      }
      return null;
    },
    enabled: !!currentTenantId,
    staleTime: STALE_TIMES.ORGANIZATIONS,
  });

  const updateOrganization = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof settingsApi.updateOrganization>[1] }) =>
      settingsApi.updateOrganization(id, data),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.organizations.detail(variables.id) });
      queryClient.invalidateQueries({ queryKey: queryKeys.organizations.all });
    },
  });

  const archiveOrganization = useMutation({
    mutationFn: settingsApi.archiveOrganization,
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.organizations.detail(id) });
      queryClient.invalidateQueries({ queryKey: queryKeys.organizations.all });
    },
  });

  const deleteOrganization = useMutation({
    mutationFn: settingsApi.deleteOrganization,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.organizations.all });
    },
  });

  const orgData = organizationQuery.data;
  const isLoading = organizationQuery.isLoading;
  const isError = organizationQuery.isError;

  const user: UserProfile = useMemo(() => ({
    id: authUser?.id || '',
    name: authUser?.email?.split('@')[0] || 'Пользователь',
    email: authUser?.email || '',
    role: authUser?.role || 'manager',
    roleLabel: authUser?.role === 'admin' ? 'Администратор' : 'Менеджер',
    organizationId: currentTenantId || authUser?.customer_id || '',
    organizationName: orgData?.name || 'Организация',
    avatar: (authUser?.email?.split('@')[0] || 'Пользователь').charAt(0).toUpperCase(),
  }), [authUser, currentTenantId, orgData?.name]);

  const organization: OrganizationSettings = useMemo(() => {
    return orgData ? {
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
  }, [orgData]);

  const technical: TechnicalInfo = useMemo(() => ({
    apiBaseUrl: process.env.NEXT_PUBLIC_API_URL || '/api/v1',
    status: 'connected',
    frontendVersion: process.env.NEXT_PUBLIC_APP_VERSION || 'dev',
    backendVersion: 'v1',
  }), []);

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
