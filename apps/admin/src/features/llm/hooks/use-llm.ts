import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { llmApi, LLMProvider as ApiLLMProvider, SupportedProviderType } from '../api/llm-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { queryKeys } from '@/shared/lib/query-keys';

export type LLMProvider = ApiLLMProvider;

export function useSupportedProviderTypes(enabled = true) {
  const query = useQuery<SupportedProviderType[]>({
    queryKey: queryKeys.llm.supportedTypes,
    queryFn: ({ signal }) => llmApi.getSupportedTypes(signal),
    staleTime: 10 * 60 * 1000,
    enabled,
  });

  return {
    providerTypes: query.data || [],
    isLoading: query.isLoading,
    isError: query.isError,
  };
}

export function useLLM(enabled = true) {
  const queryClient = useQueryClient();
  const { isAdmin, hasCapability } = useAuth();
  const { currentTenantId } = useTenant();
  const canRead = isAdmin || hasCapability(CAPABILITIES.INTEGRATIONS_MANAGE);

  const query = useQuery<LLMProvider[]>({
    queryKey: queryKeys.llm.providers(currentTenantId),
    queryFn: ({ signal }) => llmApi.getAll(signal),
    enabled: enabled && canRead && (!isAdmin || !!currentTenantId),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.llm.providersRoot });
  };

  const createProvider = useMutation({
    mutationFn: llmApi.create,
    onSuccess: invalidate,
  });

  const updateProvider = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof llmApi.update>[1] }) =>
      llmApi.update(id, data),
    onSuccess: invalidate,
  });

  const deleteProvider = useMutation({
    mutationFn: llmApi.delete,
    onSuccess: invalidate,
  });

  return {
    providers: query.data || [],
    isLoading: query.isLoading,
    isError: query.isError,
    refetch: query.refetch,
    createProvider,
    updateProvider,
    deleteProvider,
    isCreating: createProvider.isPending,
    isUpdating: updateProvider.isPending,
    isDeleting: deleteProvider.isPending,
  };
}
