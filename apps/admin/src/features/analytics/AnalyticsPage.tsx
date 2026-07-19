// src/features/analytics/AnalyticsPage.tsx
'use client';

import { useState } from 'react';
import { useAnalytics } from './hooks/use-analytics';
import { OverviewTab } from './components/OverviewTab';
import { AgentsTab } from './components/AgentsTab';
import { ErrorsTab } from './components/ErrorsTab';

type TabType = 'overview' | 'agents' | 'errors';

const TABS: { id: TabType; label: string }[] = [
  { id: 'overview', label: 'Общая' },
  { id: 'agents', label: 'По агентам' },
  { id: 'errors', label: 'Ошибки' },
];

export function AnalyticsPage() {
  const { overview, dailyData, agentsStats, errors, isLoading } = useAnalytics();
  const [activeTab, setActiveTab] = useState<TabType>('overview');

  if (isLoading) {
    return <div className="text-center py-12">Загрузка...</div>;
  }

  const renderTab = () => {
    switch (activeTab) {
      case 'overview':
        return <OverviewTab overview={overview} dailyData={dailyData} />;
      case 'agents':
        return <AgentsTab agents={agentsStats} />;
      case 'errors':
        return <ErrorsTab errors={errors} />;
      default:
        return null;
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">📊 Аналитика работы ботов</h1>
        <p className="text-muted-foreground text-sm">
          Детальная статистика работы системы
        </p>
      </div>

      <div className="flex gap-6 border-b">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`pb-2 text-sm font-medium transition-colors border-b-2 ${
              activeTab === tab.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {renderTab()}
    </div>
  );
}