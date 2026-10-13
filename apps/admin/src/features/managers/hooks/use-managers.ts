import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { managersApi, type ManagerRole, type UpdateManagerDto } from '../api/managers-api';
import { useTenant } from '@/providers/TenantProvider';

export const MANAGERS_QUERY_KEY = ['managers'];

export function useManagers(enabled = true) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const queryKey = [...MANAGERS_QUERY_KEY, currentTenantId];

  const managersQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => managersApi.list(signal),
    enabled: enabled && !!currentTenantId,
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: MANAGERS_QUERY_KEY });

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

  const changeRole = useMutation({
    mutationFn: ({ id, role }: { id: string; role: ManagerRole }) =>
      managersApi.changeRole(id, role),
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
    changeRole,
  };
}
