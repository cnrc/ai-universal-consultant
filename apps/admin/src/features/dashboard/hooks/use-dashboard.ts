import { useQuery } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { type IconName } from '@/shared/components/ui/Icons';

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
  getAgents: () => apiClient<Agent[]>('/agents'),
  getDocuments: () => apiClient<Document[]>('/knowledge/documents'),
  getPrices: () => apiClient<Price[]>('/prices'),
  getKeys: () => apiClient<Key[]>('/widget-access/keys'),
  getDialogs: () => apiClient<DialogListResponse>('/dialogs'),
  getOrders: () => apiClient<Order[]>('/orders'),
};

export function useDashboard() {
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const agentsQuery = useQuery({
    queryKey: ['dashboard', 'agents', currentTenantId],
    queryFn: dashboardApi.getAgents,
    enabled: !isAdmin || !!currentTenantId,
  });

  const documentsQuery = useQuery({
    queryKey: ['dashboard', 'documents', currentTenantId],
    queryFn: dashboardApi.getDocuments,
    enabled: !isAdmin || !!currentTenantId,
  });

  const pricesQuery = useQuery({
    queryKey: ['dashboard', 'prices', currentTenantId],
    queryFn: dashboardApi.getPrices,
    enabled: !isAdmin || !!currentTenantId,
  });

  const keysQuery = useQuery({
    queryKey: ['dashboard', 'keys', currentTenantId],
    queryFn: dashboardApi.getKeys,
    enabled: !isAdmin || !!currentTenantId,
  });

  const dialogsQuery = useQuery({
    queryKey: ['dashboard', 'dialogs', currentTenantId],
    queryFn: dashboardApi.getDialogs,
    enabled: !isAdmin || !!currentTenantId,
  });

  const ordersQuery = useQuery({
    queryKey: ['dashboard', 'orders', currentTenantId],
    queryFn: dashboardApi.getOrders,
    enabled: !isAdmin || !!currentTenantId,
  });

  const isLoading = 
    agentsQuery.isLoading ||
    documentsQuery.isLoading ||
    pricesQuery.isLoading ||
    keysQuery.isLoading ||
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
  const orders = ordersQuery.data || [];

  const activeChats = dialogs.filter(
    (dialog) => dialog.status === 'active' || dialog.status === 'open'
  );

  const escalationChats = dialogs.filter(
    (dialog) => dialog.status === 'escalated'
  );

  const stats: DashboardStats = {
    activeAgents: agents.filter((agent) => agent.is_active === true).length,
    totalAgents: agents.length,
    documents: documents.length,
    pricingItems: prices.length,
    apiKeys: keys.length,
    totalChats: dialogs.length,
    activeChats: activeChats.length,
  };

  const analytics: DashboardAnalytics = {
    totalRequests: 0,
    successRate: 0,
    errorRate: 0,
    conversions: 0,
    activeChats: activeChats.length,
    escalationChats: escalationChats.length,
    totalOrders: orders.length,
  };

  const actions: QuickAction[] = [
    { 
      label: 'Создать агента', 
      desc: 'Настроить нового ИИ-консультанта', 
      icon: 'Bot',
      href: '/agents' 
    },
    { 
      label: 'Загрузить документ', 
      desc: 'Пополнить базу знаний', 
      icon: 'Upload',
      href: '/knowledge' 
    },
    { 
      label: 'Добавить позицию прайса', 
      desc: 'Товар, услуга или цена', 
      icon: 'Tag',
      href: '/pricing' 
    },
    { 
      label: 'Выпустить API-ключ', 
      desc: 'Для встраивания виджета', 
      icon: 'Key',
      href: '/settings/widget' 
    },
  ];

  return {
    stats,
    analytics,
    actions,
    isLoading,
    isError,
    refetch: () => {
      agentsQuery.refetch();
      documentsQuery.refetch();
      pricesQuery.refetch();
      keysQuery.refetch();
      dialogsQuery.refetch();
      ordersQuery.refetch();
    },
  };
}