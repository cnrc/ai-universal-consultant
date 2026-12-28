import { useMemo } from 'react';
import {
  useQueries,
  useQuery,
  useMutation,
  useQueryClient,
} from '@tanstack/react-query';
import {
  keysApi,
  ApiKey as ApiKeyResponse,
  CreateKeyDto,
  CreateDomainDto,
  UpdateDomainDto,
} from '../api/keys-api';
import { useAgentsList } from '@/features/agents/hooks/use-agents';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys } from '@/shared/lib/query-keys';

export interface ApiKey {
  id: string;
  name: string;
  agent_id: string;
  agent_name: string;
  organization_id: string;
  organization_name: string;
  created_at: string;
}

export interface ApiKeyDomain {
  id: string;
  api_key_id: string;
  domain_name: string;
  organization_id: string;
  organization_name: string;
  created_at: string;
}

export const WIDGET_QUERY_KEY = queryKeys.widget.root;

interface UseWidgetOptions {
  /** Домены (и N запросов по ключам) нужны только на вкладке «Домены». */
  includeDomains?: boolean;
}

export function useWidget(options: UseWidgetOptions = {}) {
  const { includeDomains = true } = options;

  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();
  const canQuery = !isAdmin || !!currentTenantId;

  const keysQuery = useQuery({
    queryKey: queryKeys.widget.keys(currentTenantId),
    queryFn: ({ signal }) => keysApi.getAll(signal),
    enabled: canQuery,
  });

  // Список агентов для имён берём из общего кэша (без повторного
  // /agents + /llm + /prompts, как было раньше).
  const { agents } = useAgentsList(canQuery);

  const apiKeys = useMemo<ApiKey[]>(() => {
    const keys = keysQuery.data || [];
    const agentMap = new Map(agents.map((a) => [a.id, a.name]));
    const orgName = 'Организация';

    return keys.map((item: ApiKeyResponse) => ({
      id: item.id,
      name: item.name,
      agent_id: item.agent_id,
      agent_name: agentMap.get(item.agent_id) || 'Агент не найден',
      organization_id: item.customer_id,
      organization_name: orgName,
      created_at: new Date().toISOString(),
    }));
  }, [keysQuery.data, agents]);

  const keyIds = keysQuery.data || [];

  // Один query на ключ вместо одного общего запроса с N+1 внутри:
  // каждый результат кэшируется отдельно, а при includeDomains=false
  // запросы вообще не создаются.
  const domainQueries = useQueries({
    queries: includeDomains
      ? keyIds.map((key) => ({
          queryKey: queryKeys.widget.domains(currentTenantId, key.id),
          queryFn: ({ signal }: { signal: AbortSignal }) =>
            keysApi.getDomains(key.id, signal),
          enabled: canQuery,
          staleTime: 30_000,
        }))
      : [],
  });

  const domains = useMemo<ApiKeyDomain[]>(
    () =>
      domainQueries.flatMap((query) =>
        (query.data || []).map((d) => ({
          id: d.id,
          api_key_id: d.api_key_id,
          domain_name: d.domain_name,
          organization_id: d.customer_id,
          organization_name: 'Организация',
          created_at: new Date().toISOString(),
        })),
      ),
    [domainQueries],
  );

  const invalidateKeys = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.widget.keysRoot });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const invalidateDomains = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.widget.domainsRoot });
  };

  const createKey = useMutation({
    mutationFn: (data: CreateKeyDto) => keysApi.create(data),
    onSuccess: () => {
      invalidateKeys();
      invalidateDomains();
    },
  });

  const rotateKey = useMutation({
    mutationFn: (id: string) => keysApi.rotate(id),
    onSuccess: invalidateKeys,
  });

  const deleteKey = useMutation({
    mutationFn: keysApi.delete,
    onSuccess: () => {
      invalidateKeys();
      invalidateDomains();
    },
  });

  const addDomain = useMutation({
    mutationFn: (data: CreateDomainDto) => keysApi.addDomain(data),
    onSuccess: invalidateDomains,
  });

  const updateDomain = useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateDomainDto }) =>
      keysApi.updateDomain(id, data),
    onSuccess: invalidateDomains,
  });

  const deleteDomain = useMutation({
    mutationFn: keysApi.deleteDomain,
    onSuccess: invalidateDomains,
  });

  const getDomainsByKey = useMutation({
    mutationFn: (keyId: string) => keysApi.getDomains(keyId),
  });

  const isKeysLoading = keysQuery.isLoading;
  const isDomainsLoading =
    includeDomains &&
    (keysQuery.isLoading || domainQueries.some((query) => query.isLoading));

  return {
    apiKeys,
    domains,
    isLoading: isKeysLoading || isDomainsLoading,
    isKeysLoading,
    isDomainsLoading,
    isError: keysQuery.isError,
    refetch: () => {
      keysQuery.refetch();
      domainQueries.forEach((query) => {
        if (query.isEnabled) query.refetch();
      });
    },
    createKey,
    rotateKey,
    deleteKey,
    addDomain,
    updateDomain,
    deleteDomain,
    getDomainsByKey,
    isCreating: createKey.isPending,
    isRotating: rotateKey.isPending,
    isDeleting: deleteKey.isPending,
    isAddingDomain: addDomain.isPending,
  };
}
