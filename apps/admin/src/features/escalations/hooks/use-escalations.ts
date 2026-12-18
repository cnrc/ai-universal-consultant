import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import { escalationsApi } from '../api/escalations-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys } from '@/shared/lib/query-keys';

export const ESCALATIONS_QUERY_KEY = queryKeys.escalations.root;

export function useEscalations(statusFilter?: string) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const query = useQuery({
    queryKey: queryKeys.escalations.list(currentTenantId, statusFilter),
    queryFn: async ({ signal }) => {
      const data = await escalationsApi.getEscalations(statusFilter ? { status: statusFilter } : {}, signal);
      return data.escalations;
    },
    enabled: !isAdmin || !!currentTenantId,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
    placeholderData: keepPreviousData,
    // Открытые эскалации обновляем чаще; пустой список не опрашиваем.
    refetchInterval: (query) => {
      const data = query.state.data;
      const hasOpen = Array.isArray(data) && data.some(
        (e) => e.status === 'open' || e.status === 'in_progress'
      );
      return hasOpen ? 10000 : false;
    },
  });

  const resolveEscalation = useMutation({
    mutationFn: ({ id, notes }: { id: string; notes?: string }) =>
      escalationsApi.resolveEscalation(id, notes),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.escalations.root });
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
