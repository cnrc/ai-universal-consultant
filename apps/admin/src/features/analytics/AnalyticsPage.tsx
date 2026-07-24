'use client';

import { useState } from 'react';
import { useAnalytics } from './hooks/use-analytics';
import { OverviewTab } from './components/OverviewTab';
import { AgentsTab } from './components/AgentsTab';
import { ErrorsTab } from './components/ErrorsTab';
import { LayoutDashboard, Bot, AlertTriangle } from 'lucide-react';

type TabType = 'overview' | 'agents' | 'errors';

const TABS: { id: TabType; label: string; icon: React.ReactNode }[] = [
  { id: 'overview', label: 'Общая', icon: <LayoutDashboard className="w-4 h-4" /> },
  { id: 'agents', label: 'По агентам', icon: <Bot className="w-4 h-4" /> },
  { id: 'errors', label: 'Ошибки', icon: <AlertTriangle className="w-4 h-4" /> },
];

export function AnalyticsPage() {
  const [activeTab, setActiveTab] = useState<TabType>('overview');
  const { overview, dailyData, agentsStats, errors, isLoading } = useAnalytics();

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="animate-pulse text-muted-foreground">Загрузка аналитики...</div>
      </div>
    );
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
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Аналитика работы ботов</h1>
          <p className="text-muted-foreground text-sm">
            Детальная статистика работы системы
          </p>
        </div>
      </div>

      <div className="flex gap-6 border-b">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 pb-2 text-sm font-medium transition-colors border-b-2 ${
              activeTab === tab.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      {renderTab()}
    </div>
  );
}