import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES, type Capability } from '@/shared/lib/capabilities';
import { type IconName } from '@/shared/components/ui/Icons';
import { queryKeys } from '@/shared/lib/query-keys';

export interface DashboardStats {
  activeAgents: number;
  totalAgents: number;
  documents: number;
  pricingItems: number;
  apiKeys: number;
  totalChats: number;
  activeChats: number;
}

export interface DashboardAnalytics {
  totalRequests: number;
  successRate: number;
  errorRate: number;
  conversions: number;
  activeChats: number;
  escalationChats: number;
  totalOrders: number;
}

export interface QuickAction {
  label: string;
  desc: string;
  icon: IconName;
  href: string;
  capability: Capability;
}

interface DashboardSummaryResponse {
  total_agents: number | null;
  active_agents: number | null;
  documents: number | null;
  pricing_items: number | null;
  api_keys: number | null;
  total_chats: number | null;
  active_chats: number | null;
  escalation_chats: number | null;
  total_orders: number | null;
}

export function useDashboard() {
  const { currentTenantId } = useTenant();
  const { isAdmin, hasCapability } = useAuth();

  // Дашборд агрегирует данные из нескольких ресурсов, часть которых
  // требует capabilities, которых у Manager по умолчанию нет. Backend
  // сам отдаёт null для недоступных счётчиков, а страница скрывает
  // соответствующие карточки через capabilities.
  const hasTenantContext = !isAdmin || !!currentTenantId;

  const summaryQuery = useQuery({
    queryKey: queryKeys.dashboard.summary(currentTenantId),
    queryFn: ({ signal }) =>
      apiClient<DashboardSummaryResponse>('/dashboard/summary', { signal }),
    enabled: hasTenantContext,
    staleTime: 30_000,
  });

  const summary = summaryQuery.data;

  const stats = useMemo<DashboardStats>(
    () => ({
      activeAgents: summary?.active_agents ?? 0,
      totalAgents: summary?.total_agents ?? 0,
      documents: summary?.documents ?? 0,
      pricingItems: summary?.pricing_items ?? 0,
      apiKeys: summary?.api_keys ?? 0,
      totalChats: summary?.total_chats ?? 0,
      activeChats: summary?.active_chats ?? 0,
    }),
    [summary],
  );

  const analytics = useMemo<DashboardAnalytics>(
    () => ({
      totalRequests: 0,
      successRate: 0,
      errorRate: 0,
      conversions: 0,
      activeChats: summary?.active_chats ?? 0,
      escalationChats: summary?.escalation_chats ?? 0,
      totalOrders: summary?.total_orders ?? 0,
    }),
    [summary],
  );

  const actions = useMemo<QuickAction[]>(() => {
    const allActions: QuickAction[] = [
      {
        label: 'Создать агента',
        desc: 'Настроить нового ИИ-консультанта',
        icon: 'Bot',
        href: '/agents',
        capability: CAPABILITIES.AGENTS_MANAGE,
      },
      {
        label: 'Загрузить документ',
        desc: 'Пополнить базу знаний',
        icon: 'Upload',
        href: '/knowledge',
        capability: CAPABILITIES.KNOWLEDGE_WRITE,
      },
      {
        label: 'Добавить позицию прайса',
        desc: 'Товар, услуга или цена',
        icon: 'Tag',
        href: '/pricing',
        capability: CAPABILITIES.PRICING_WRITE,
      },
      {
        label: 'Выпустить API-ключ',
        desc: 'Для встраивания виджета',
        icon: 'Key',
        href: '/settings/widget',
        capability: CAPABILITIES.INTEGRATIONS_MANAGE,
      },
    ];
    return allActions.filter(
      (action) => isAdmin || hasCapability(action.capability),
    );
  }, [isAdmin, hasCapability]);

  return {
    stats,
    analytics,
    actions,
    isLoading: summaryQuery.isLoading,
    isError: summaryQuery.isError,
    refetch: summaryQuery.refetch,
  };
}
