import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { llmApi, LLMProvider as ApiLLMProvider, SupportedProviderType } from '../api/llm-api';

export type LLMProvider = ApiLLMProvider;
export function useSupportedProviderTypes() {
  const query = useQuery<SupportedProviderType[]>({
    queryKey: ['llm-supported-provider-types'],
    queryFn: ({ signal }) => llmApi.getSupportedTypes(signal),
    staleTime: 10 * 60 * 1000,
  });

  return {
    providerTypes: query.data || [],
    isLoading: query.isLoading,
    isError: query.isError,
  };
}

export function useLLM() {
  const queryClient = useQueryClient();

  const query = useQuery<LLMProvider[]>({
    queryKey: ['llm-providers'],
    queryFn: ({ signal }) => llmApi.getAll(signal),
  });

  const createProvider = useMutation({
    mutationFn: llmApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['llm-providers'] });
    },
  });

  const updateProvider = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof llmApi.update>[1] }) =>
      llmApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['llm-providers'] });
    },
  });

  const deleteProvider = useMutation({
    mutationFn: llmApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['llm-providers'] });
    },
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