import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { managersApi, type UpdateManagerDto } from '../api/managers-api';
import { useTenant } from '@/providers/TenantProvider';
import { queryKeys } from '@/shared/lib/query-keys';

export const MANAGERS_QUERY_KEY = queryKeys.managers.root;

export function useManagers(enabled = true) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const queryKey = queryKeys.managers.list(currentTenantId);

  const managersQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => managersApi.list(signal),
    enabled: enabled && !!currentTenantId,
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.managers.root });

  const inviteManager = useMutation({
    mutationFn: managersApi.invite,
    onSuccess: invalidate,
  });

  const resendInvite = useMutation({
    mutationFn: managersApi.resendInvite,
    onSuccess: invalidate,
  });

  const updateManager = useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateManagerDto }) =>
      managersApi.update(id, data),
    onSuccess: invalidate,
  });

  const disableManager = useMutation({
    mutationFn: managersApi.disable,
    onSuccess: invalidate,
  });

  const enableManager = useMutation({
    mutationFn: managersApi.enable,
    onSuccess: invalidate,
  });

  return {
    managers: managersQuery.data ?? [],
    isLoading: managersQuery.isLoading,
    isError: managersQuery.isError,
    refetch: managersQuery.refetch,
    inviteManager,
    resendInvite,
    updateManager,
    disableManager,
    enableManager,
  };
}
