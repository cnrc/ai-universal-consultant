import { useMemo, useCallback } from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES, type Capability } from '@/shared/lib/capabilities';
import { type IconName } from '@/shared/components/ui/Icons';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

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

interface Agent {
  id: string;
  is_active: boolean;
  name: string;
}

interface Document {
  id: string;
}

interface Price {
  id: string;
}

interface Key {
  id: string;
}

interface Dialog {
  id: string;
  status: 'active' | 'open' | 'closed' | 'escalated' | 'processing';
}

interface DialogListResponse {
  items: Dialog[];
  total: number;
  skip: number;
  limit: number;
}

interface Order {
  id: string;
}

const dashboardApi = {
  getAgents: (signal?: AbortSignal) => apiClient<Agent[]>('/agents', { signal }),
  getDocuments: (signal?: AbortSignal) => apiClient<Document[]>('/knowledge/documents', { signal }),
  getPrices: (signal?: AbortSignal) => apiClient<Price[]>('/prices', { signal }),
  getKeys: (signal?: AbortSignal) => apiClient<Key[]>('/widget-access/keys', { signal }),
  getDialogs: (signal?: AbortSignal) => apiClient<DialogListResponse>('/dialogs', { params: { limit: 100 }, signal }),
  getOrders: (signal?: AbortSignal) => apiClient<Order[]>('/orders', { signal }),
};

export function useDashboard() {
  const { currentTenantId } = useTenant();
  const { isAdmin, hasCapability } = useAuth();

  // Дашборд агрегирует данные из нескольких ресурсов, часть из которых
  // требует capabilities, которых у Manager по умолчанию нет
  // (agents.read, integrations.manage — см. app.core.capabilities на
  // backend). Не запрашиваем их без соответствующего права, иначе 403
  // по одному ресурсу превращает в "ошибку" весь дашборд целиком.
  //
  // ВАЖНО: `enabled` в useQuery предотвращает только АВТОМАТИЧЕСКИЙ
  // запуск запроса — вызов .refetch() его игнорирует и форсирует запрос
  // в любом случае (это поведение TanStack Query, не баг). Поэтому одно
  // и то же условие вычисляется в переменную и переиспользуется как для
  // `enabled`, так и для guard'а перед каждым .refetch() ниже — иначе
  // кнопка "Повторить" при временном сбое повторно бьёт и в запрещённые
  // Manager'у ресурсы, получает 403 и не даёт восстановить загрузку.
  const canReadAgents = isAdmin || hasCapability(CAPABILITIES.AGENTS_READ);
  const canManageIntegrations = isAdmin || hasCapability(CAPABILITIES.INTEGRATIONS_MANAGE);
  const hasTenantContext = !isAdmin || !!currentTenantId;

  const agentsEnabled = canReadAgents && hasTenantContext;
  const documentsEnabled = hasTenantContext;
  const pricesEnabled = hasTenantContext;
  const keysEnabled = canManageIntegrations && hasTenantContext;
  const dialogsEnabled = hasTenantContext;
  const ordersEnabled = hasTenantContext;

  const agentsQuery = useQuery({
    queryKey: queryKeys.agents.list(currentTenantId),
    queryFn: ({ signal }) => dashboardApi.getAgents(signal),
    enabled: agentsEnabled,
    staleTime: STALE_TIMES.AGENTS,
  });

  const documentsQuery = useQuery({
    queryKey: queryKeys.knowledge.documents(currentTenantId),
    queryFn: ({ signal }) => dashboardApi.getDocuments(signal),
    enabled: documentsEnabled,
    staleTime: STALE_TIMES.KNOWLEDGE,
  });

  const pricesQuery = useQuery({
    queryKey: queryKeys.pricing.prices(currentTenantId),
    queryFn: ({ signal }) => dashboardApi.getPrices(signal),
    enabled: pricesEnabled,
    staleTime: STALE_TIMES.PRICING,
  });

  const keysQuery = useQuery({
    queryKey: queryKeys.widget.keys(currentTenantId),
    queryFn: ({ signal }) => dashboardApi.getKeys(signal),
    enabled: keysEnabled,
    staleTime: STALE_TIMES.WIDGET,
  });

  const dialogsQuery = useQuery({
    queryKey: queryKeys.chats.list(currentTenantId),
    queryFn: ({ signal }) => dashboardApi.getDialogs(signal),
    enabled: dialogsEnabled,
    staleTime: STALE_TIMES.CHATS,
  });

  const ordersQuery = useQuery({
    queryKey: queryKeys.orders.list(currentTenantId),
    queryFn: ({ signal }) => dashboardApi.getOrders(signal),
    enabled: ordersEnabled,
    staleTime: STALE_TIMES.CHATS,
  });

  const isLoading = 
    agentsQuery.isLoading ||
    documentsQuery.isLoading ||
    pricesQuery.isLoading ||
    keysQuery.isLoading ||
    dialogsQuery.isLoading ||
    ordersQuery.isLoading;

  const isStatsLoading =
    agentsQuery.isLoading ||
    documentsQuery.isLoading ||
    pricesQuery.isLoading ||
    keysQuery.isLoading;

  const isAnalyticsLoading =
    dialogsQuery.isLoading ||
    ordersQuery.isLoading;

  const isError = 
    agentsQuery.isError ||
    documentsQuery.isError ||
    pricesQuery.isError ||
    keysQuery.isError ||
    dialogsQuery.isError ||
    ordersQuery.isError;

  const agents = agentsQuery.data || [];
  const documents = documentsQuery.data || [];
  const prices = pricesQuery.data || [];
  const keys = keysQuery.data || [];
  const dialogsData = dialogsQuery.data;
  const dialogs = dialogsData?.items || [];
  const totalDialogs = dialogsData?.total ?? dialogs.length;
  const orders = ordersQuery.data || [];

  const { stats, analytics } = useMemo(() => {
    const activeChats = dialogs.filter(
      (dialog) => dialog.status === 'active' || dialog.status === 'open'
    );
    const escalationChats = dialogs.filter(
      (dialog) => dialog.status === 'escalated'
    );

    const calculatedStats: DashboardStats = {
      activeAgents: agents.filter((agent) => agent.is_active === true).length,
      totalAgents: agents.length,
      documents: documents.length,
      pricingItems: prices.length,
      apiKeys: keys.length,
      totalChats: totalDialogs,
      activeChats: activeChats.length,
    };

    const calculatedAnalytics: DashboardAnalytics = {
      totalRequests: totalDialogs,
      successRate: totalDialogs > 0 ? Math.round(((totalDialogs - escalationChats.length) / totalDialogs) * 100) : 0,
      errorRate: totalDialogs > 0 ? Math.round((escalationChats.length / totalDialogs) * 100) : 0,
      conversions: 0,
      activeChats: activeChats.length,
      escalationChats: escalationChats.length,
      totalOrders: orders.length,
    };

    return { stats: calculatedStats, analytics: calculatedAnalytics };
  }, [agents, documents, prices, keys, dialogs, totalDialogs, orders]);

  const actions: QuickAction[] = useMemo(() => {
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
      (action) => isAdmin || hasCapability(action.capability)
    );
  }, [isAdmin, hasCapability]);

  const refetch = useCallback(() => {
    if (agentsEnabled) agentsQuery.refetch();
    if (documentsEnabled) documentsQuery.refetch();
    if (pricesEnabled) pricesQuery.refetch();
    if (keysEnabled) keysQuery.refetch();
    if (dialogsEnabled) dialogsQuery.refetch();
    if (ordersEnabled) ordersQuery.refetch();
  }, [
    agentsEnabled,
    documentsEnabled,
    pricesEnabled,
    keysEnabled,
    dialogsEnabled,
    ordersEnabled,
    agentsQuery,
    documentsQuery,
    pricesQuery,
    keysQuery,
    dialogsQuery,
    ordersQuery,
  ]);

  return {
    stats,
    analytics,
    actions,
    isLoading,
    isStatsLoading,
    isAnalyticsLoading,
    isError,
    refetch,
  };
}