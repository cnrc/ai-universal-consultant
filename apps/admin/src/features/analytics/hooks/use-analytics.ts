import { useQuery } from '@tanstack/react-query';
import { analyticsApi, AnalyticsOverview, DailyData, AgentStats } from '../api/analytics-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';

export const ANALYTICS_QUERY_KEY = ['analytics'];

export function useAnalytics() {
  const { currentTenantId } = useTenant();
  const { isAdmin, hasCapability } = useAuth();

  // Аналитика собирается на фронте из нескольких ресурсов. analytics.read
  // даёт доступ только к самой аналитике — счётчик агентов дополнительно
  // требует agents.read (см. app.core.capabilities на backend), поэтому
  // без него просто не запрашиваем /agents/, а не показываем страницу
  // целиком как "ошибка".
  //
  // ВАЖНО: `enabled` в useQuery предотвращает только АВТОМАТИЧЕСКИЙ
  // запуск запроса — вызов .refetch() его игнорирует и форсирует запрос
  // в любом случае (это поведение TanStack Query, не баг). Поэтому одно
  // и то же условие вычисляется в переменную и переиспользуется как для
  // `enabled`, так и для guard'а перед каждым .refetch() ниже — иначе
  // кнопка "Повторить" при временном сбое повторно бьёт и в запрещённые
  // Manager'у ресурсы, получает 403 и не даёт восстановить загрузку.
  const canReadAgents = isAdmin || hasCapability(CAPABILITIES.AGENTS_READ);
  const hasTenantContext = !isAdmin || !!currentTenantId;

  const agentsEnabled = canReadAgents && hasTenantContext;
  const dialogsEnabled = hasTenantContext;
  const pricesEnabled = hasTenantContext;
  const documentsEnabled = hasTenantContext;

  const agentsQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'agents', currentTenantId],
    queryFn: ({ signal }) => analyticsApi.getAgents(signal),
    enabled: agentsEnabled,
  });

  const dialogsQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'dialogs', currentTenantId],
    queryFn: ({ signal }) => analyticsApi.getDialogs(500, signal),
    enabled: dialogsEnabled,
  });

  const pricesQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'prices', currentTenantId],
    queryFn: ({ signal }) => analyticsApi.getPrices(signal),
    enabled: pricesEnabled,
  });

  const documentsQuery = useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, 'documents', currentTenantId],
    queryFn: ({ signal }) => analyticsApi.getDocuments(signal),
    enabled: documentsEnabled,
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
    if (dialog.status === 'escalated') {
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

  return {
    overview,
    dailyData,
    agentsStats: agentStats,
    isLoading,
    isError,
    refetch: () => {
      if (agentsEnabled) agentsQuery.refetch();
      if (dialogsEnabled) dialogsQuery.refetch();
      if (pricesEnabled) pricesQuery.refetch();
      if (documentsEnabled) documentsQuery.refetch();
    },
  };
}