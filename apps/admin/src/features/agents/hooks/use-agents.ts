import { useMemo, useCallback } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { agentsApi, Agent as ApiAgent, CreateAgentDto } from '../api/agents-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { llmApi } from '@/features/llm/api/llm-api';
import { promptsApi } from '@/features/prompts/api/prompts-api';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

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

export const AGENTS_QUERY_KEY = queryKeys.agents.all;

export function useAgents() {
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const { currentTenantId } = useTenant();

  const rawAgentsQuery = useQuery({
    queryKey: queryKeys.agents.list(currentTenantId),
    queryFn: ({ signal }) => agentsApi.getAll(undefined, signal),
    enabled: !isAdmin || !!currentTenantId,
    staleTime: STALE_TIMES.AGENTS,
  });

  const llmQuery = useQuery({
    queryKey: queryKeys.llm.list(),
    queryFn: ({ signal }) => llmApi.getAll(signal),
    staleTime: STALE_TIMES.AGENTS,
  });

  const promptsQuery = useQuery({
    queryKey: queryKeys.prompts.list(currentTenantId),
    queryFn: ({ signal }) => promptsApi.getAll(undefined, signal),
    enabled: !isAdmin || !!currentTenantId,
    staleTime: STALE_TIMES.AGENTS,
  });

  const agents: Agent[] = useMemo(() => {
    const rawAgents = rawAgentsQuery.data || [];
    const llmProviders = llmQuery.data || [];
    const prompts = promptsQuery.data || [];

    const llmMap = new Map(
      llmProviders.map((p) => [p.id, { provider_type: p.provider_type, model_name: p.model_name }])
    );
    const promptMap = new Map(
      prompts.map((p) => [p.id, p.name])
    );

    return rawAgents.map((apiAgent: ApiAgent) => {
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
  }, [rawAgentsQuery.data, llmQuery.data, promptsQuery.data]);

  const createAgent = useMutation({
    mutationFn: (data: CreateAgentDto) => agentsApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.agents.all });
    },
  });

  const updateAgent = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof agentsApi.update>[1] }) =>
      agentsApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.agents.all });
    },
  });

  const deleteAgent = useMutation({
    mutationFn: agentsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.agents.all });
    },
  });

  const toggleAgent = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      agentsApi.update(id, { is_active }),
    onMutate: async ({ id, is_active }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.agents.list(currentTenantId) });
      const previousAgents = queryClient.getQueryData<ApiAgent[]>(queryKeys.agents.list(currentTenantId));

      if (previousAgents) {
        queryClient.setQueryData<ApiAgent[]>(
          queryKeys.agents.list(currentTenantId),
          previousAgents.map((a) => (a.id === id ? { ...a, is_active } : a))
        );
      }
      return { previousAgents };
    },
    onError: (_err, _vars, context) => {
      if (context?.previousAgents) {
        queryClient.setQueryData(queryKeys.agents.list(currentTenantId), context.previousAgents);
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.agents.all });
    },
  });

  const refetch = useCallback(() => {
    rawAgentsQuery.refetch();
    llmQuery.refetch();
    promptsQuery.refetch();
  }, [rawAgentsQuery, llmQuery, promptsQuery]);

  return {
    agents,
    isLoading: rawAgentsQuery.isLoading,
    isError: rawAgentsQuery.isError,
    refetch,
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