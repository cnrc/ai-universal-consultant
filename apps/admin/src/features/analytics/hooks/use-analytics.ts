import { useQuery } from '@tanstack/react-query';
import { analyticsApi, AnalyticsOverview, DailyData, AgentStats, ErrorStats } from '../api/analytics-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';

export const ANALYTICS_QUERY_KEY = ['analytics'];

export function useAnalytics() {
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const agentsQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'agents', currentTenantId],
    queryFn: () => analyticsApi.getAgents(),
    enabled: !isAdmin || !!currentTenantId,
  });

  const dialogsQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'dialogs', currentTenantId],
    queryFn: () => analyticsApi.getDialogs(500),
    enabled: !isAdmin || !!currentTenantId,
  });

  const pricesQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'prices', currentTenantId],
    queryFn: () => analyticsApi.getPrices(),
    enabled: !isAdmin || !!currentTenantId,
  });

  const documentsQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'documents', currentTenantId],
    queryFn: () => analyticsApi.getDocuments(),
    enabled: !isAdmin || !!currentTenantId,
  });

  const isLoading = agentsQuery.isLoading || dialogsQuery.isLoading || pricesQuery.isLoading || documentsQuery.isLoading;
  const isError = agentsQuery.isError || dialogsQuery.isError || pricesQuery.isError || documentsQuery.isError;

  const agents = agentsQuery.data || [];
  const dialogsData = dialogsQuery.data;
  const dialogs = dialogsData?.items || [];
  const prices = pricesQuery.data || [];
  const documents = documentsQuery.data || [];

  const activeAgents = agents.filter((a) => a.is_active).length;
  const activeChats = dialogs.filter((d) => d.status === 'active').length;
  const escalatedChats = dialogs.filter((d) => d.status === 'escalated').length;
  const closedChats = dialogs.filter((d) => d.status === 'closed').length;

  const totalChats = dialogs.length;
  
  const overview: AnalyticsOverview = {
    totalRequests: totalChats,
    successRate: totalChats > 0 ? Math.round((closedChats / totalChats) * 100) : 0,
    errorRate: totalChats > 0 ? Math.round((escalatedChats / totalChats) * 100) : 0,
    escalationRate: totalChats > 0 ? Math.round((escalatedChats / totalChats) * 100) : 0,
    conversions: prices.length,
    conversionRate: totalChats > 0 ? Math.round((prices.length / totalChats) * 100) : 0,
    totalChats,
    activeChats,
    totalAgents: agents.length,
    activeAgents,
    totalDocuments: documents.length,
    totalPrices: prices.length,
  };

  const dailyMap = new Map<string, { requests: number; errors: number; purchases: number }>();
  
  dialogs.forEach((dialog) => {
    const date = new Date(dialog.created_at).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
    if (!dailyMap.has(date)) {
      dailyMap.set(date, { requests: 0, errors: 0, purchases: 0 });
    }
    const entry = dailyMap.get(date)!;
    entry.requests += 1;
    if (dialog.status === 'escalated' || dialog.status === 'closed') {
      entry.errors += 1;
    }
  });

  prices.forEach((price) => {
    const date = new Date(price.created_at || Date.now()).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
    if (dailyMap.has(date)) {
      dailyMap.get(date)!.purchases += 1;
    }
  });

  const dailyData: DailyData[] = Array.from(dailyMap.entries())
    .map(([date, data]) => ({
      date,
      requests: data.requests,
      errors: data.errors,
      purchases: data.purchases,
    }))
    .sort((a, b) => a.date.localeCompare(b.date));

  const agentStats: AgentStats[] = agents.map((agent) => {
    const agentDialogs = dialogs.filter((d) => d.agent_id === agent.id);
    const total = agentDialogs.length;
    const escalated = agentDialogs.filter((d) => d.status === 'escalated').length;
    const closed = agentDialogs.filter((d) => d.status === 'closed').length;
    
    return {
      name: agent.name,
      requests: total,
      success: total > 0 ? Math.round((closed / total) * 100) : 0,
      escalations: total > 0 ? Math.round((escalated / total) * 100) : 0,
    };
  });

  const errorMap = new Map<string, { code: string; count: number; description: string }>();
  
  const escalatedCount = dialogs.filter((d) => d.status === 'escalated').length;
  if (escalatedCount > 0) {
    errorMap.set('ESCALATION', {
      code: 'ESCALATION',
      count: escalatedCount,
      description: 'Диалоги, переданные менеджеру',
    });
  }

  const closedCount = dialogs.filter((d) => d.status === 'closed').length;
  if (closedCount > 0) {
    errorMap.set('CLOSED', {
      code: 'CLOSED',
      count: closedCount,
      description: 'Завершенные диалоги',
    });
  }

  const errors: ErrorStats[] = Array.from(errorMap.values());

  return {
    overview,
    dailyData,
    agentsStats: agentStats,
    errors,
    isLoading,
    isError,
    refetch: () => {
      agentsQuery.refetch();
      dialogsQuery.refetch();
      pricesQuery.refetch();
      documentsQuery.refetch();
    },
  };
}