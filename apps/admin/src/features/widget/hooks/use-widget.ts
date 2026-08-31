import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  keysApi, 
  ApiKey as ApiKeyResponse,
  CreateKeyDto, 
  CreateDomainDto, 
  UpdateDomainDto 
} from '../api/keys-api';
import { agentsApi } from '@/features/agents/api/agents-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';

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

export const WIDGET_QUERY_KEY = ['widget'];

export function useWidget() {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const keysQuery = useQuery({
    queryKey: [...WIDGET_QUERY_KEY, 'keys', currentTenantId],
    queryFn: async ({ signal }) => {
      const keys = await keysApi.getAll(signal);
      
      const agents = await agentsApi.getAll(undefined, signal);
      const agentMap = new Map(
        agents.map((a) => [a.id, a.name])
      );
      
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
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const domainsQuery = useQuery({
    queryKey: [...WIDGET_QUERY_KEY, 'domains', currentTenantId],
    queryFn: async ({ signal }) => {
      const keys = await keysApi.getAll(signal);
      const allDomains: ApiKeyDomain[] = [];
      
      for (const key of keys) {
        try {
          const domains = await keysApi.getDomains(key.id, signal);
          allDomains.push(...domains.map((d) => ({
            id: d.id,
            api_key_id: d.api_key_id,
            domain_name: d.domain_name,
            organization_id: d.customer_id,
            organization_name: 'Организация',
            created_at: new Date().toISOString(),
          })));
        } catch {
        }
      }
      
      return allDomains;
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const createKey = useMutation({
    mutationFn: (data: CreateKeyDto) => keysApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'keys'] });
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'domains'] });
    },
  });

  const rotateKey = useMutation({
    mutationFn: (id: string) => keysApi.rotate(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'keys'] });
    },
  });

  const deleteKey = useMutation({
    mutationFn: keysApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'keys'] });
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'domains'] });
    },
  });

  const addDomain = useMutation({
    mutationFn: (data: CreateDomainDto) => keysApi.addDomain(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'domains'] });
    },
  });

  const updateDomain = useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateDomainDto }) =>
      keysApi.updateDomain(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'domains'] });
    },
  });

  const deleteDomain = useMutation({
    mutationFn: keysApi.deleteDomain,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...WIDGET_QUERY_KEY, 'domains'] });
    },
  });

  const getDomainsByKey = useMutation({
    mutationFn: (keyId: string) => keysApi.getDomains(keyId),
  });

  return {
    apiKeys: keysQuery.data || [],
    domains: domainsQuery.data || [],
    isLoading: keysQuery.isLoading || domainsQuery.isLoading,
    isError: keysQuery.isError || domainsQuery.isError,
    refetch: () => {
      keysQuery.refetch();
      domainsQuery.refetch();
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