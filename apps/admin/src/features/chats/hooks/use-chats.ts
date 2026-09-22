import { useMemo } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { chatsApi, Dialog } from '../api/chats-api';
import { agentsApi } from '@/features/agents/api/agents-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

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

export const CHATS_QUERY_KEY = ['chats'];

export function useChatMessages(dialogId: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.chats.messages(dialogId),
    queryFn: ({ signal }) => chatsApi.getMessages(dialogId!, signal),
    enabled: !!dialogId,
    staleTime: STALE_TIMES.MESSAGES,
  });
}

export function useChats() {
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const agentsQuery = useQuery({
    queryKey: queryKeys.agents.list(currentTenantId),
    queryFn: ({ signal }) => agentsApi.getAll(undefined, signal),
    staleTime: STALE_TIMES.AGENTS,
    enabled: !isAdmin || !!currentTenantId,
  });

  const dialogsQuery = useQuery({
    queryKey: queryKeys.chats.list(currentTenantId),
    queryFn: ({ signal }) => chatsApi.getDialogs({ limit: 100 }, signal),
    staleTime: STALE_TIMES.CHATS,
    enabled: !isAdmin || !!currentTenantId,
  });

  const agentMap = useMemo(() => {
    const map = new Map<string, string>();
    if (agentsQuery.data) {
      for (const a of agentsQuery.data) {
        map.set(a.id, a.name);
      }
    }
    return map;
  }, [agentsQuery.data]);

  const chats = useMemo(() => {
    if (!dialogsQuery.data?.items) return [];
    const STATUS_ORDER = { active: 0, escalated: 1, closed: 2 };
    return dialogsQuery.data.items.map((dialog: Dialog) => ({
      id: dialog.id,
      lead_id: dialog.lead_id,
      lead_name: dialog.lead?.name || 'Клиент',
      lead_phone: dialog.lead?.phone || '',
      lead_email: dialog.lead?.email || '',
      agent_id: dialog.agent_id,
      agent_name: dialog.agent_name || agentMap.get(dialog.agent_id) || 'Агент',
      organization_id: dialog.customer_id,
      organization_name: 'Организация',
      status: dialog.status,
      platform: dialog.platform as 'telegram' | 'widget',
      messages: [],
      unread: 0,
      created_at: dialog.created_at,
      updated_at: dialog.updated_at,
    })).sort(
      (a, b) => (STATUS_ORDER[a.status] ?? 99) - (STATUS_ORDER[b.status] ?? 99)
    );
  }, [dialogsQuery.data, agentMap]);

  const getMessages = useMutation({
    mutationFn: (dialogId: string) => chatsApi.getMessages(dialogId),
  });

  const getDialog = useMutation({
    mutationFn: (id: string) => chatsApi.getDialog(id),
  });

  return {
    chats,
    isLoading: dialogsQuery.isLoading,
    isError: dialogsQuery.isError,
    refetch: dialogsQuery.refetch,
    getMessages,
    getDialog,
    getMessagesAsync: getMessages.mutateAsync,
    getDialogAsync: getDialog.mutateAsync,
  };
}