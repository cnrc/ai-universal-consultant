import { useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { agentsApi, Agent as ApiAgent, CreateAgentDto } from '../api/agents-api';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { useLLM } from '@/features/llm/hooks/use-llm';
import { usePrompts } from '@/features/prompts/hooks/use-prompts';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { queryKeys } from '@/shared/lib/query-keys';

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

export const AGENTS_QUERY_KEY = queryKeys.agents.root;

function mapBaseAgent(apiAgent: ApiAgent): Agent {
  return {
    id: apiAgent.id,
    name: apiAgent.name,
    is_active: apiAgent.is_active,
    tone_of_voice: apiAgent.tone_of_voice || '—',
    provider_type: '—',
    model_name: '—',
    prompt_name: '—',
    organization_id: apiAgent.customer_id,
    organization_name: 'Организация',
    provider_config_id: apiAgent.provider_config_id,
    prompt_template_id: apiAgent.prompt_template_id,
    created_at: apiAgent.created_at,
    updated_at: apiAgent.updated_at,
  };
}

/**
 * Базовый список агентов без обогащения справочниками LLM/промптов.
 * Используется Dashboard, Analytics, Chats, Widget и модалками — всем,
 * кому нужны только id/имя/статус агента. Благодаря общему ключу список
 * запрашивается один раз и переиспользуется между страницами.
 */
export function useAgentsList(enabled = true) {
  const queryClient = useQueryClient();
  const { isAdmin, hasCapability } = useAuth();
  const { currentTenantId } = useTenant();
  const canRead = isAdmin || hasCapability(CAPABILITIES.AGENTS_READ);

  const agentsQuery = useQuery({
    queryKey: queryKeys.agents.list(currentTenantId),
    queryFn: async ({ signal }) => {
      const agents = await agentsApi.getAll(undefined, signal);
      return agents.map(mapBaseAgent);
    },
    enabled: enabled && canRead && (!isAdmin || !!currentTenantId),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.agents.root });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const createAgent = useMutation({
    mutationFn: (data: CreateAgentDto) => agentsApi.create(data),
    onSuccess: invalidate,
  });

  const updateAgent = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof agentsApi.update>[1] }) =>
      agentsApi.update(id, data),
    onSuccess: invalidate,
  });

  const deleteAgent = useMutation({
    mutationFn: agentsApi.delete,
    onSuccess: invalidate,
  });

  const toggleAgent = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      agentsApi.update(id, { is_active }),
    onSuccess: invalidate,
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

/**
 * Список агентов с названиями LLM-провайдера и промпта.
 * Справочники запрашиваются через те же query-ключи, что и на страницах
 * LLM/Prompts, поэтому дублирующих запросов нет; если прав на справочники
 * нет — список агентов всё равно загружается, просто с прочерками.
 */
export function useAgents(enabled = true) {
  const list = useAgentsList(enabled);
  const { providers } = useLLM(enabled);
  const { prompts } = usePrompts(enabled);

  const agents = useMemo(() => {
    const llmMap = new Map(
      providers.map((provider) => [
        provider.id,
        { provider_type: provider.provider_type, model_name: provider.model_name },
      ]),
    );
    const promptMap = new Map(prompts.map((prompt) => [prompt.id, prompt.name]));

    return list.agents.map((agent) => {
      const llm = agent.provider_config_id
        ? llmMap.get(agent.provider_config_id)
        : undefined;
      const promptName = agent.prompt_template_id
        ? promptMap.get(agent.prompt_template_id)
        : undefined;
      return {
        ...agent,
        provider_type: llm?.provider_type || '—',
        model_name: llm?.model_name || '—',
        prompt_name: promptName || '—',
      };
    });
  }, [list.agents, providers, prompts]);

  return {
    ...list,
    agents,
  };
}
