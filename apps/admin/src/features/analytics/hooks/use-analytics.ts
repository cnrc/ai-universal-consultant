import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { analyticsApi, AnalyticsOverview, DailyData, AgentStats } from '../api/analytics-api';
import { useAgentsList } from '@/features/agents/hooks/use-agents';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { queryKeys } from '@/shared/lib/query-keys';

export const ANALYTICS_QUERY_KEY = queryKeys.analytics.root;

interface UseAnalyticsOptions {
  /** Загружать агентов только когда открыта вкладка «По агентам». */
  agentsEnabled?: boolean;
}

export function useAnalytics(options: UseAnalyticsOptions = {}) {
  const { agentsEnabled = true } = options;
  const { currentTenantId } = useTenant();
  const { isAdmin, hasCapability } = useAuth();

  // analytics.read даёт доступ только к самой аналитике — счётчик агентов
  // дополнительно требует agents.read. Без него не запрашиваем /agents/,
  // а вкладка «По агентам» скрыта на странице.
  const canReadAgents = isAdmin || hasCapability(CAPABILITIES.AGENTS_READ);
  const hasTenantContext = !isAdmin || !!currentTenantId;
  const shouldLoadAgents = agentsEnabled && canReadAgents && hasTenantContext;

  const agentsList = useAgentsList(shouldLoadAgents);
  const dialogsQuery = useQuery({
    queryKey: queryKeys.analytics.dialogs(currentTenantId, 500),
    queryFn: ({ signal }) => analyticsApi.getDialogs(500, signal),
    enabled: hasTenantContext,
  });

  const pricesQuery = useQuery({
    queryKey: queryKeys.analytics.prices(currentTenantId),
    queryFn: ({ signal }) => analyticsApi.getPrices(signal),
    enabled: hasTenantContext,
  });

  const isLoading =
    dialogsQuery.isLoading ||
    pricesQuery.isLoading ||
    (shouldLoadAgents && agentsList.isLoading);
  const isError =
    dialogsQuery.isError ||
    pricesQuery.isError ||
    (shouldLoadAgents && agentsList.isError);

  const agents = agentsList.agents;
  const dialogs = dialogsQuery.data?.items || [];
  const prices = pricesQuery.data || [];

  const overview = useMemo<AnalyticsOverview>(() => {
    const activeAgents = agents.filter((a) => a.is_active).length;
    const activeChats = dialogs.filter((d) => d.status === 'active').length;
    const escalatedChats = dialogs.filter((d) => d.status === 'escalated').length;
    const closedChats = dialogs.filter((d) => d.status === 'closed').length;

    const totalChats = dialogs.length;
    return {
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
      totalPrices: prices.length,
    };
  }, [agents, dialogs, prices]);

  const dailyData = useMemo<DailyData[]>(() => {
    const dailyMap = new Map<string, { requests: number; errors: number; purchases: number }>();

    dialogs.forEach((dialog) => {
      const date = new Date(dialog.created_at).toLocaleDateString('ru-RU', {
        day: '2-digit',
        month: '2-digit',
      });
      if (!dailyMap.has(date)) {
        dailyMap.set(date, { requests: 0, errors: 0, purchases: 0 });
      }
      const entry = dailyMap.get(date)!;
      entry.requests += 1;
      if (dialog.status === 'escalated') {
        entry.errors += 1;
      }
    });

    prices.forEach((price) => {
      const date = new Date(price.created_at || Date.now()).toLocaleDateString('ru-RU', {
        day: '2-digit',
        month: '2-digit',
      });
      if (dailyMap.has(date)) {
        dailyMap.get(date)!.purchases += 1;
      }
    });

    return Array.from(dailyMap.entries())
      .map(([date, data]) => ({
        date,
        requests: data.requests,
        errors: data.errors,
        purchases: data.purchases,
      }))
      .sort((a, b) => a.date.localeCompare(b.date));
  }, [dialogs, prices]);

  const agentsStats = useMemo<AgentStats[]>(() => {
    const byAgent = new Map<string, typeof dialogs>();
    dialogs.forEach((dialog) => {
      const list = byAgent.get(dialog.agent_id) || [];
      list.push(dialog);
      byAgent.set(dialog.agent_id, list);
    });

    return agents.map((agent) => {
      const agentDialogs = byAgent.get(agent.id) || [];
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
  }, [agents, dialogs]);

  return {
    overview,
    dailyData,
    agentsStats,
    isLoading,
    isError,
    refetch: () => {
      if (hasTenantContext) {
        dialogsQuery.refetch();
        pricesQuery.refetch();
      }
      if (shouldLoadAgents) agentsList.refetch();
    },
  };
}
