'use client';

import { useRouter } from 'next/navigation';
import { Button } from '@/shared/components/ui';
import { useDashboard } from './hooks/use-dashboard';
import { StatsGrid } from './components/StatsGrid';
import { QuickActions } from './components/QuickActions';
import { QuickLinks } from './components/QuickLinks';
import { AnalyticsPreview } from './components/AnalyticsPreview';

export function DashboardPage() {
  const router = useRouter();
  const { stats, actions, analytics, isLoading } = useDashboard();

  const handleLogout = () => {
    localStorage.removeItem('isAuthenticated');
    localStorage.removeItem('currentOrgId');
    router.push('/login');
  };

  if (isLoading) {
    return <div>Загрузка...</div>;
  }

  const statItems = [
    { label: 'Активные агенты', value: stats.activeAgents, sub: `из ${stats.totalAgents} созданных` },
    { label: 'Документов в базе', value: stats.documents, sub: 'пексировано' },
    { label: 'Позиций в прайсе', value: stats.pricingItems, sub: 'товары и услуги' },
    { label: 'API-ключей', value: stats.apiKeys, sub: 'для виджета сайта' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-start">
        <div>
          <h1 className="text-2xl font-bold">Здравствуйте, Дарья</h1>
          <p className="text-muted-foreground">
            Организация: <strong className="text-foreground">ООО «Ромашка Ритейл»</strong> · план Stage 1
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={handleLogout}>
          <svg className="w-4 h-4 mr-2" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
            <polyline points="16 17 21 12 16 7" />
            <line x1="21" y1="12" x2="9" y2="12" />
          </svg>
          Выйти
        </Button>
      </div>

      <StatsGrid items={statItems} />
      роинд
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <QuickActions items={actions} />
        <div className="space-y-6">
          <QuickLinks />
          <AnalyticsPreview data={analytics} />
        </div>
      </div>
    </div>
  );
}