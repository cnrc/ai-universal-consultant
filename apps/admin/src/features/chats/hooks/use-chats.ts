import { useQuery, useMutation} from '@tanstack/react-query';
import { chatsApi, Dialog } from '../api/chats-api';
import { agentsApi } from '@/features/agents/api/agents-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';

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

export function useChats() {
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const dialogsQuery = useQuery({
    queryKey: [...CHATS_QUERY_KEY, currentTenantId],
    queryFn: async ({ signal }) => {
      const response = await chatsApi.getDialogs({ limit: 100 }, signal);

      const agents = await agentsApi.getAll(undefined, signal);
      const agentMap = new Map(
        agents.map((a) => [a.id, a.name])
      );
      
      const orgName = 'Организация';
      
      return response.items.map((dialog: Dialog) => ({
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
      }));
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const getMessages = useMutation({
    mutationFn: (dialogId: string) => chatsApi.getMessages(dialogId),
  });

  const getDialog = useMutation({
    mutationFn: (id: string) => chatsApi.getDialog(id),
  });

  const STATUS_ORDER = { active: 0, escalated: 1, closed: 2 };
  
  const sortedChats = [...(dialogsQuery.data || [])].sort(
    (a, b) => (STATUS_ORDER[a.status] ?? 99) - (STATUS_ORDER[b.status] ?? 99)
  );

  return {
    chats: sortedChats,
    isLoading: dialogsQuery.isLoading,
    isError: dialogsQuery.isError,
    refetch: dialogsQuery.refetch,
    getMessages,
    getDialog,
    getMessagesAsync: getMessages.mutateAsync,
    getDialogAsync: getDialog.mutateAsync,
  };
}