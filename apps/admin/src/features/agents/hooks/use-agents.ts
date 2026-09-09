import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { agentsApi, Agent as ApiAgent, CreateAgentDto } from '../api/agents-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { llmApi } from '@/features/llm/api/llm-api';
import { promptsApi } from '@/features/prompts/api/prompts-api';

export interface Agent {
  id: string;
  name: string;
  is_active: boolean;
  tone_of_voice: string;
  provider_type: string;
  model_name: string;
  prompt_name: string;
  organization_id: string;
  organization_name: string;
  provider_config_id?: string;
  prompt_template_id?: string;
  created_at: string;
  updated_at: string;
}

export const AGENTS_QUERY_KEY = ['agents'];

export function useAgents() {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const { currentTenantId } = useTenant();

  const agentsQuery = useQuery({
    queryKey: [...AGENTS_QUERY_KEY, currentTenantId],
    queryFn: async ({ signal }) => {
      const agents = await agentsApi.getAll(undefined, signal);
      
      const [llmProviders, prompts] = await Promise.all([
        llmApi.getAll(signal),
        promptsApi.getAll(undefined, signal),
      ]);

      const llmMap = new Map(
        llmProviders.map((p) => [p.id, { provider_type: p.provider_type, model_name: p.model_name }])
      );
      const promptMap = new Map(
        prompts.map((p) => [p.id, p.name])
      );

      return agents.map((apiAgent: ApiAgent) => {
        const llm = apiAgent.provider_config_id ? llmMap.get(apiAgent.provider_config_id) : null;
        const promptName = apiAgent.prompt_template_id ? promptMap.get(apiAgent.prompt_template_id) : null;

        return {
          id: apiAgent.id,
          name: apiAgent.name,
          is_active: apiAgent.is_active,
          tone_of_voice: apiAgent.tone_of_voice || '—',
          provider_type: llm?.provider_type || '—',
          model_name: llm?.model_name || '—',
          prompt_name: promptName || '—',
          organization_id: apiAgent.customer_id,
          organization_name: 'Организация',
          provider_config_id: apiAgent.provider_config_id,
          prompt_template_id: apiAgent.prompt_template_id,
          created_at: apiAgent.created_at,
          updated_at: apiAgent.updated_at,
        };
      });
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const createAgent = useMutation({
    mutationFn: (data: CreateAgentDto) => {
      return agentsApi.create(data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENTS_QUERY_KEY });
    },
  });

  const updateAgent = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof agentsApi.update>[1] }) =>
      agentsApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENTS_QUERY_KEY });
    },
  });

  const deleteAgent = useMutation({
    mutationFn: agentsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENTS_QUERY_KEY });
    },
  });

  const toggleAgent = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      agentsApi.update(id, { is_active }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENTS_QUERY_KEY });
    },
  });

  return {
    agents: agentsQuery.data || [],
    isLoading: agentsQuery.isLoading,
    isError: agentsQuery.isError,
    refetch: agentsQuery.refetch,
    createAgent,
    updateAgent,
    deleteAgent,
    toggleAgent,
    isCreating: createAgent.isPending,
    isUpdating: updateAgent.isPending,
    isDeleting: deleteAgent.isPending,
    isToggling: toggleAgent.isPending,
  };
}