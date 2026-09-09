import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { promptsApi, PromptTemplate } from '../api/prompts-api';
import { useAuth } from '@/features/auth/hooks/use-auth';

export type Prompt = PromptTemplate;

export function usePrompts() {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();

  const currentOrgId = typeof window !== 'undefined' 
    ? localStorage.getItem('currentOrgId') 
    : null;

  const query = useQuery<PromptTemplate[]>({
    queryKey: ['prompts', currentOrgId],
    queryFn: async ({ signal }) => {
      let url = '/prompt-templates/';
      if (isAdmin && currentOrgId) {
        url += `?organization_id=${currentOrgId}`;
      }
      return await promptsApi.getAll(url, signal);
    },
    enabled: !isAdmin || !!currentOrgId,
  });

  const createPrompt = useMutation({
    mutationFn: (data: { name: string; template_text: string }) => {
      const payload: { name: string; template_text: string; organization_id?: string } = {
        name: data.name,
        template_text: data.template_text,
      };
      if (currentOrgId && isAdmin) {
        payload.organization_id = currentOrgId;
      }
      return promptsApi.create(payload);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['prompts'] });
    },
  });

  const updatePrompt = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof promptsApi.update>[1] }) =>
      promptsApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['prompts'] });
    },
  });

  const deletePrompt = useMutation({
    mutationFn: promptsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['prompts'] });
    },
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