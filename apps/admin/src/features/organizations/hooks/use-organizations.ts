import { useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { organizationsApi } from '../api/organizations-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys } from '@/shared/lib/query-keys';

/**
 * Организация текущего пользователя (manager). Ключ общий для Sidebar,
 * Header и Dashboard, поэтому запрос выполняется один раз.
 */
export function useMyOrganization(enabled = true) {
  const { isAdmin, user } = useAuth();
  return useQuery({
    queryKey: queryKeys.organization.my,
    queryFn: ({ signal }) => organizationsApi.getMyOrganization(signal),
    enabled: enabled && !isAdmin && !!user,
  });
}

/**
 * Организация по id (admin). Один и тот же ключ используют Header,
 * Dashboard и Settings — запрос /customers/{id} не дублируется.
 */
export function useOrganizationDetail(
  tenantId: string | null,
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.organization.detail(tenantId),
    queryFn: ({ signal }) => {
      if (!tenantId) return null;
      return organizationsApi.getById(tenantId, signal);
    },
    enabled: enabled && !!tenantId,
  });
}

export function useOrganizations() {
  const queryClient = useQueryClient();

  const organizationsQuery = useQuery({
    queryKey: queryKeys.organizations.list,
    queryFn: ({ signal }) => organizationsApi.getAll(signal),
  });

  const organizations = organizationsQuery.data || [];

  // Счётчики агентов приходят в самом списке организаций (agents_count),
  // без N+1 запросов /agents/?customer_id=... на каждую организацию.
  const organizationsAgentsCount = useMemo<Record<string, number>>(
    () =>
      Object.fromEntries(
        organizations.map((org) => [org.id, org.agents_count ?? 0]),
      ),
    [organizations],
  );

  const invalidateOrganizations = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.organizations.root });
    queryClient.invalidateQueries({ queryKey: queryKeys.organization.root });
  };

  const createOrganization = useMutation({
    mutationFn: organizationsApi.create,
    onSuccess: invalidateOrganizations,
  });

  const updateOrganization = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof organizationsApi.update>[1] }) =>
      organizationsApi.update(id, data),
    onSuccess: invalidateOrganizations,
  });

  const deleteOrganization = useMutation({
    mutationFn: organizationsApi.delete,
    onSuccess: invalidateOrganizations,
  });

  return {
    organizations,
    organizationsAgentsCount,
    // Только первая загрузка самого списка (react-query: isLoading == нет
    // данных и идёт первый запрос). Фоновое обновление после мутаций
    // не должно переключать страницу в состояние загрузки/ошибки.
    isLoading: organizationsQuery.isLoading,
    isError: organizationsQuery.isError && organizationsQuery.data === undefined,
    isAgentsCountLoading: false,
    refetch: () => {
      organizationsQuery.refetch();
    },
    createOrganization,
    updateOrganization,
    deleteOrganization,
    isCreating: createOrganization.isPending,
    isUpdating: updateOrganization.isPending,
    isDeleting: deleteOrganization.isPending,
  };
}
