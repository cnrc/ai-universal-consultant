'use client';

import { useRouter } from 'next/navigation';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { useDashboard } from './hooks/use-dashboard';
import { StatsGrid } from './components/StatsGrid';
import { QuickActions } from './components/QuickActions';
import { QuickLinks } from './components/QuickLinks';
import { AnalyticsPreview } from './components/AnalyticsPreview';
import { Icon } from '@/shared/components/ui/Icons';
import { Badge, DataState } from '@/shared/components/ui';
import { useQuery } from '@tanstack/react-query';
import { organizationsApi } from '@/features/organizations/api/organizations-api';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';
import { CAPABILITIES } from '@/shared/lib/capabilities';

export function DashboardPage() {
  const router = useRouter();
  const { user, isAdmin, hasCapability } = useAuth();
  const { currentTenantId, clearTenant } = useTenant();
  const { stats, actions, analytics, isLoading, isError, refetch } = useDashboard();

  usePagePerformance('dashboard', isLoading);

  const { data: myOrganization } = useQuery({
    queryKey: ['my-organization'],
    queryFn: ({ signal }) => organizationsApi.getMyOrganization(signal),
    enabled: !isAdmin && !!user,
  });

  const { data: currentOrg } = useQuery({
    queryKey: ['current-organization', currentTenantId],
    queryFn: ({ signal }) => {
      if (currentTenantId) {
        return organizationsApi.getById(currentTenantId, signal);
      }
      return null;
    },
    enabled: isAdmin && !!currentTenantId,
  });

  if (isAdmin && !currentTenantId) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[60vh] text-center">
        <Icon name="Building2" size={48} className="text-muted-foreground mb-4" />
        <h2 className="text-xl font-semibold">Организация не выбрана</h2>
        <p className="text-muted-foreground mt-2 max-w-md">
          Выберите организацию из списка, чтобы увидеть её дашборд, агентов и настройки.
        </p>
        <button
          onClick={() => router.push('/organizations')}
          className="mt-4 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
        >
          К списку организаций
        </button>
      </div>
    );
  }

  const getOrgDisplay = () => {
    if (!isAdmin && myOrganization) {
      return {
        name: myOrganization.name,
        status: myOrganization.status,
        description: myOrganization.description,
      };
    }
    if (isAdmin && currentOrg) {
      return {
        name: currentOrg.name,
        status: currentOrg.status,
        description: currentOrg.description,
      };
    }
    return {
      name: 'Организация не выбрана',
      status: 'archived' as const,
      description: 'Выберите организацию для работы',
    };
  };

  const orgDisplay = getOrgDisplay();

  const statItems = [
    {
      label: 'Активные агенты',
      value: stats.activeAgents,
      sub: `из ${stats.totalAgents} созданных`,
      capability: CAPABILITIES.AGENTS_READ,
    },
    {
      label: 'Документов в базе',
      value: stats.documents,
      sub: 'проиндексировано',
      capability: CAPABILITIES.KNOWLEDGE_READ,
    },
    {
      label: 'Позиций в прайсе',
      value: stats.pricingItems,
      sub: 'товары и услуги',
      capability: CAPABILITIES.PRICING_READ,
    },
    {
      label: 'API-ключей',
      value: stats.apiKeys,
      sub: 'для виджета сайта',
      capability: CAPABILITIES.INTEGRATIONS_MANAGE,
    },
  ].filter((item) => isAdmin || hasCapability(item.capability));

  return (
    <PagePerfProfiler id="dashboard">
    <div className="space-y-6">
      <div className="flex justify-between items-start">
        <div>
          {/* Статус организации */}
          {(currentOrg || myOrganization) && (
            <div className="flex items-center gap-2 mb-2">
              <Badge variant={orgDisplay.status === 'active' ? 'success' : 'secondary'}>
                {orgDisplay.status === 'active' ? 'Организация активна' : 'Организация в архиве'}
              </Badge>
              {isAdmin && currentTenantId && (
                <button
                  onClick={clearTenant}
                  className="text-xs text-muted-foreground hover:text-primary transition-colors"
                >
                  Выйти из организации
                </button>
              )}
            </div>
          )}
          
          {/* Название организации */}
          <h1 className="text-2xl font-bold">
            {orgDisplay.name}
          </h1>
          
          {/* Описание организации */}
          <p className="text-muted-foreground text-sm mt-1">
            {orgDisplay.description} 
            <span className="mx-2">•</span>
            Вы вошли как {user?.role === 'admin' ? 'Администратор' : 'Менеджер'}
          </p>
        </div>
      </div>
      {isLoading || isError ? (
        <DataState
          isLoading={isLoading}
          isError={isError}
          onRetry={refetch}
          loadingLabel="Загружаем статистику…"
          errorLabel="Не удалось загрузить статистику дашборда"
          minHeight="min-h-[140px]"
        />
      ) : (
        <StatsGrid items={statItems} />
      )}

      <QuickLinks />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <QuickActions items={actions} />
        <div className="space-y-6">
          {isLoading || isError ? (
            <DataState
              isLoading={isLoading}
              isError={isError}
              onRetry={refetch}
              loadingLabel="Загружаем аналитику…"
              minHeight="min-h-[140px]"
            />
          ) : (
            <AnalyticsPreview data={analytics} />
          )}
        </div>
      </div>
    </div>
    </PagePerfProfiler>
  );
}