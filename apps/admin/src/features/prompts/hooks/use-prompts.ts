import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { promptsApi, PromptTemplate } from '../api/prompts-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { queryKeys } from '@/shared/lib/query-keys';

export type Prompt = PromptTemplate;

export function usePrompts(enabled = true) {
  const queryClient = useQueryClient();
  const { isAdmin, hasCapability } = useAuth();
  const { currentTenantId } = useTenant();
  const canRead = isAdmin || hasCapability(CAPABILITIES.PROMPTS_READ);

  const query = useQuery<PromptTemplate[]>({
    queryKey: queryKeys.prompts.list(currentTenantId),
    queryFn: ({ signal }) => promptsApi.getAll(undefined, signal),
    enabled: enabled && canRead && (!isAdmin || !!currentTenantId),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.prompts.listRoot });
  };

  const createPrompt = useMutation({
    mutationFn: (data: { name: string; template_text: string }) => {
      const payload: { name: string; template_text: string; organization_id?: string } = {
        name: data.name,
        template_text: data.template_text,
      };
      if (currentTenantId && isAdmin) {
        payload.organization_id = currentTenantId;
      }
      return promptsApi.create(payload);
    },
    onSuccess: invalidate,
  });

  const updatePrompt = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof promptsApi.update>[1] }) =>
      promptsApi.update(id, data),
    onSuccess: invalidate,
  });

  const deletePrompt = useMutation({
    mutationFn: promptsApi.delete,
    onSuccess: invalidate,
  });

  return {
    prompts: query.data || [],
    isLoading: query.isLoading,
    isError: query.isError,
    refetch: query.refetch,
    createPrompt,
    updatePrompt,
    deletePrompt,
    isCreating: createPrompt.isPending,
    isUpdating: updatePrompt.isPending,
    isDeleting: deletePrompt.isPending,
  };
}
