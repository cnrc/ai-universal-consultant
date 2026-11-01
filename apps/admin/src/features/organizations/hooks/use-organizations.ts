import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { organizationsApi } from '../api/organizations-api';
import { apiClient } from '@/api/client';
import type { Agent } from '@/features/agents/api/agents-api';

export function useOrganizations() {
  const queryClient = useQueryClient();

  const organizationsQuery = useQuery({
    queryKey: ['organizations'],
    queryFn: ({ signal }) => organizationsApi.getAll(signal),
  });

  const agentsCountQuery = useQuery({
    queryKey: ['organizations-agents-count'],
    queryFn: async ({ signal }) => {
      const organizations = organizationsQuery.data || [];
      const counts: Record<string, number> = {};

      await Promise.all(
        organizations.map(async (org) => {
          try {
            const agents = await apiClient<Agent[]>('/agents/', {
              params: { customer_id: org.id },
              signal,
            });
            counts[org.id] = agents.length;
          } catch {
            counts[org.id] = 0;
          }
        })
      );
      
      return counts;
    },
    enabled: (organizationsQuery.data?.length ?? 0) > 0,
  });

  const createOrganization = useMutation({
    mutationFn: organizationsApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['organizations'] });
      queryClient.invalidateQueries({ queryKey: ['organizations-agents-count'] });
    },
  });

  const updateOrganization = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof organizationsApi.update>[1] }) =>
      organizationsApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['organizations'] });
    },
  });

  const deleteOrganization = useMutation({
    mutationFn: organizationsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['organizations'] });
    },
  });

  return {
    organizations: organizationsQuery.data || [],
    organizationsAgentsCount: agentsCountQuery.data || {},
    // Только первая загрузка самого списка (react-query: isLoading == нет
    // данных и идёт первый запрос). Фоновое обновление после мутаций и
    // подгрузка счётчиков агентов не должны переключать страницу в
    // состояние загрузки/ошибки.
    isLoading: organizationsQuery.isLoading,
    isError: organizationsQuery.isError && organizationsQuery.data === undefined,
    isAgentsCountLoading: agentsCountQuery.isLoading,
    refetch: () => {
      organizationsQuery.refetch();
      agentsCountQuery.refetch();
    },
    createOrganization,
    updateOrganization,
    deleteOrganization,
    isCreating: createOrganization.isPending,
    isUpdating: updateOrganization.isPending,  
    isDeleting: deleteOrganization.isPending,
  };
}