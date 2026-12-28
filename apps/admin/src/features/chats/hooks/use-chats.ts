import { useMemo } from 'react';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { chatsApi, Dialog, DialogMessage } from '../api/chats-api';
import { useAgentsList } from '@/features/agents/hooks/use-agents';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { queryKeys } from '@/shared/lib/query-keys';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  created_at: string;
}

export interface Chat {
  id: string;
  lead_id: string;
  lead_name: string;
  lead_phone: string;
  lead_email: string;
  agent_id: string;
  agent_name: string;
  organization_id: string;
  organization_name: string;
  status: 'active' | 'closed' | 'escalated';
  platform: 'telegram' | 'widget';
  messages: ChatMessage[];
  unread: number;
  created_at: string;
  updated_at: string;
}

export const CHATS_QUERY_KEY = queryKeys.dialogs.root;
export const CHATS_PAGE_SIZE = 50;

const STATUS_ORDER: Record<string, number> = {
  active: 0,
  escalated: 1,
  closed: 2,
};

export function useChats() {
  const { currentTenantId } = useTenant();
  const { isAdmin, hasCapability } = useAuth();
  const canReadAgents = isAdmin || hasCapability(CAPABILITIES.AGENTS_READ);

  // Список агентов — отдельный общий запрос из кэша. Он не блокирует
  // показ диалогов: пока имена не пришли, показывается fallback.
  const { agents } = useAgentsList(canReadAgents);

  const dialogsQuery = useInfiniteQuery({
    queryKey: queryKeys.dialogs.list(currentTenantId, CHATS_PAGE_SIZE),
    queryFn: ({ pageParam, signal }) =>
      chatsApi.getDialogs(
        { skip: pageParam, limit: CHATS_PAGE_SIZE },
        signal,
      ),
    initialPageParam: 0,
    getNextPageParam: (lastPage, allPages) => {
      const loaded = allPages.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < lastPage.total ? loaded : undefined;
    },
    enabled: !isAdmin || !!currentTenantId,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  });

  const chats = useMemo<Chat[]>(() => {
    const agentMap = new Map(agents.map((a) => [a.id, a.name]));
    const orgName = 'Организация';
    const items = dialogsQuery.data?.pages.flatMap((page) => page.items) ?? [];

    return items
      .map((dialog: Dialog) => ({
        id: dialog.id,
        lead_id: dialog.lead_id,
        lead_name: dialog.lead?.name || 'Клиент',
        lead_phone: dialog.lead?.phone || '',
        lead_email: dialog.lead?.email || '',
        agent_id: dialog.agent_id,
        agent_name: dialog.agent_name || agentMap.get(dialog.agent_id) || 'Агент',
        organization_id: dialog.customer_id,
        organization_name: orgName,
        status: dialog.status,
        platform: dialog.platform as 'telegram' | 'widget',
        messages: [],
        unread: 0,
        created_at: dialog.created_at,
        updated_at: dialog.updated_at,
      }))
      .sort(
        (a, b) =>
          (STATUS_ORDER[a.status] ?? 99) - (STATUS_ORDER[b.status] ?? 99),
      );
  }, [dialogsQuery.data, agents]);

  return {
    chats,
    isLoading: dialogsQuery.isLoading,
    isError: dialogsQuery.isError,
    refetch: dialogsQuery.refetch,
    hasNextPage: dialogsQuery.hasNextPage,
    fetchNextPage: dialogsQuery.fetchNextPage,
    isFetchingNextPage: dialogsQuery.isFetchingNextPage,
  };
}

/**
 * Сообщения выбранного диалога. Обычный query (а не mutation):
 * кэшируется по dialogId, отменяется через AbortSignal и не перезапрашивается
 * при повторном выборе чата в пределах staleTime.
 */
export function useChatMessages(dialogId: string | null) {
  return useQuery<DialogMessage[]>({
    queryKey: queryKeys.dialogs.messages(dialogId),
    queryFn: ({ signal }) => chatsApi.getMessages(dialogId!, signal),
    enabled: !!dialogId,
    staleTime: 30_000,
  });
}
