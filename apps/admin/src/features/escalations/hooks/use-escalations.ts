import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { escalationsApi } from '../api/escalations-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';

export const ESCALATIONS_QUERY_KEY = ['escalations'];

export function useEscalations(statusFilter?: string) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const query = useQuery({
    queryKey: [...ESCALATIONS_QUERY_KEY, currentTenantId, statusFilter],
    queryFn: async ({ signal }) => {
      const data = await escalationsApi.getEscalations(statusFilter ? { status: statusFilter } : {}, signal);
      return data.escalations;
    },
    enabled: !isAdmin || !!currentTenantId,
    // Открытые эскалации обновляем чаще — менеджер должен видеть новые в реальном времени
    refetchInterval: (query) => {
      const data = query.state.data;
      const hasOpen = Array.isArray(data) && data.some(
        (e) => e.status === 'open' || e.status === 'in_progress'
      );
      return hasOpen ? 10000 : 30000;
    },
  });

  const resolveEscalation = useMutation({
    mutationFn: ({ id, notes }: { id: string; notes?: string }) =>
      escalationsApi.resolveEscalation(id, notes),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ESCALATIONS_QUERY_KEY });
    },
  });

  return {
    escalations: query.data || [],
    isLoading: query.isLoading,
    isError: query.isError,
    refetch: query.refetch,
    resolveEscalation,
    isResolving: resolveEscalation.isPending,
  };
}