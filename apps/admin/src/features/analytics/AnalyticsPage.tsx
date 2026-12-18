'use client';

import { useState } from 'react';
import dynamic from 'next/dynamic';
import { useAnalytics } from './hooks/use-analytics';
import { LayoutDashboard, Bot } from 'lucide-react';
import { DataState } from '@/shared/components/ui';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';

// OverviewTab тянет recharts — грузим только когда реально активна эта вкладка.
const OverviewTab = dynamic(() => import('./components/OverviewTab').then((m) => m.OverviewTab));
const AgentsTab = dynamic(() => import('./components/AgentsTab').then((m) => m.AgentsTab));

type TabType = 'overview' | 'agents';

interface TabDef {
  id: TabType;
  label: string;
  icon: React.ReactNode;
  /** Не задано — вкладка видна всем, у кого вообще есть доступ на страницу. */
  capability?: string;
}

const TABS: TabDef[] = [
  { id: 'overview', label: 'Общая', icon: <LayoutDashboard className="w-4 h-4" /> },
  {
    id: 'agents',
    label: 'По агентам',
    icon: <Bot className="w-4 h-4" />,
    // agentsStats собирается на фронте из /agents/, которое требует
    // agents.read — у Manager по умолчанию его нет (см.
    // app.core.capabilities на backend). Без этого права agentsStats
    // всегда пуст, и вкладка показывала бы "0 агентов / NaN%" как будто
    // агентов действительно нет, хотя на деле просто нет прав их
    // увидеть — поэтому вкладку скрываем полностью, а не рендерим с
    // фиктивными нулями.
    capability: CAPABILITIES.AGENTS_READ,
  },
];

export function AnalyticsPage() {
  const { isAdmin, hasCapability } = useAuth();
  const visibleTabs = TABS.filter((tab) => !tab.capability || isAdmin || hasCapability(tab.capability));

  const [activeTab, setActiveTab] = useState<TabType>('overview');

  // Защита на случай, если activeTab указывает на скрытую вкладку
  // (например, capabilities обновились между рендерами).
  const effectiveTab = visibleTabs.some((tab) => tab.id === activeTab) ? activeTab : 'overview';

  const { overview, dailyData, agentsStats, isLoading, isError, refetch } = useAnalytics({
    agentsEnabled: effectiveTab === 'agents',
  });

  usePagePerformance('analytics', isLoading);

  const renderTab = () => {
    switch (effectiveTab) {
      case 'overview':
        return <OverviewTab overview={overview} dailyData={dailyData} />;
      case 'agents':
        return <AgentsTab agents={agentsStats} />;
      default:
        return null;
    }
  };

  return (
    <PagePerfProfiler id="analytics">
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Аналитика работы ботов</h1>
          <p className="text-muted-foreground text-sm">
            Детальная статистика работы системы
          </p>
        </div>
      </div>

      <div className="flex gap-6 border-b">
        {visibleTabs.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 pb-2 text-sm font-medium transition-colors border-b-2 ${
              effectiveTab === tab.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      {isLoading || isError ? (
        <DataState
          isLoading={isLoading}
          isError={isError}
          onRetry={refetch}
          loadingLabel="Загружаем аналитику…"
          errorLabel="Не удалось загрузить аналитику"
        />
      ) : (
        renderTab()
      )}
    </div>
    </PagePerfProfiler>
  );
}