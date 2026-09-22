import { memo, useMemo } from 'react';
import { MessageSquare, TrendingUp, AlertCircle, ShoppingBag } from 'lucide-react';
import type { AnalyticsOverview, DailyData } from '../api/analytics-api';
import { StatsCard } from './StatsCard';
import { MetricBar } from './MetricBar';

interface OverviewTabProps {
  overview: AnalyticsOverview;
  dailyData: DailyData[];
}

export const OverviewTab = memo(function OverviewTab({ overview, dailyData }: OverviewTabProps) {
  const maxRequests = useMemo(
    () => Math.max(...dailyData.map((d) => d.requests), 1),
    [dailyData]
  );

  return (
    <div className="space-y-6">
      {/* Stats Grid */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatsCard
          label="Всего запросов"
          value={overview.totalRequests.toLocaleString()}
          icon={<MessageSquare className="w-5 h-5" />}
        />
        <StatsCard
          label="Успешность"
          value={`${overview.successRate}%`}
          icon={<TrendingUp className="w-5 h-5" />}
        />
        <StatsCard
          label="Сбои"
          value={`${overview.errorRate}%`}
          icon={<AlertCircle className="w-5 h-5" />}
        />
        <StatsCard
          label="Конверсия"
          value={`${overview.conversionRate}%`}
          icon={<ShoppingBag className="w-5 h-5" />}
        />
      </div>

      {/* Main Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Daily Chart */}
        <div className="lg:col-span-2 border rounded-lg p-4">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
              Динамика запросов
            </h3>
            <div className="flex items-center gap-3 text-xs text-muted-foreground">
              <span className="flex items-center gap-1">
                <span className="w-3 h-3 bg-primary rounded-sm" />
                Запросы
              </span>
              <span className="flex items-center gap-1">
                <span className="w-3 h-3 bg-red-500 rounded-sm" />
                Сбои
              </span>
              <span className="flex items-center gap-1">
                <span className="w-3 h-3 bg-green-500 rounded-sm" />
                Покупки
              </span>
            </div>
          </div>
          <div className="flex items-end gap-2 h-48">
            {dailyData.map((day) => {
              const height = (day.requests / maxRequests) * 100;
              const errorHeight = (day.errors / maxRequests) * 100;
              const purchaseHeight = (day.purchases / maxRequests) * 100;
              return (
                <div key={day.date} className="flex-1 flex flex-col items-center gap-1">
                  <div className="w-full flex flex-col items-center gap-0.5">
                    <div
                      className="w-2 bg-green-500 rounded-sm transition-all"
                      style={{ height: `${purchaseHeight * 0.5}px`, minHeight: '2px' }}
                    />
                    <div
                      className="w-2 bg-red-500 rounded-sm transition-all"
                      style={{ height: `${errorHeight * 0.5}px`, minHeight: '2px' }}
                    />
                    <div
                      className="w-4 bg-primary rounded-sm transition-all"
                      style={{ height: `${height}px`, minHeight: '4px' }}
                    />
                  </div>
                  <span className="text-[10px] text-muted-foreground">{day.date}</span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Quick Stats */}
        <div className="border rounded-lg p-4 space-y-4">
          <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
            Текущие показатели
          </h3>
          <div className="space-y-3">
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Активных чатов</span>
              <span className="text-lg font-bold">{overview.activeChats}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Всего диалогов</span>
              <span className="text-lg font-bold">{overview.totalChats.toLocaleString()}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Покупок</span>
              <span className="text-lg font-bold">{overview.conversions.toLocaleString()}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Эскалаций</span>
              <span className="text-lg font-bold text-yellow-600">{overview.escalationRate}%</span>
            </div>
          </div>
        </div>
      </div>

      {/* Metrics */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="border rounded-lg p-4">
          <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-4">
            Качество ответов
          </h3>
          <MetricBar label="Успешность" value={overview.successRate} color="success" />
          <MetricBar label="Сбои" value={overview.errorRate} color="danger" className="mt-3" />
        </div>
        <div className="border rounded-lg p-4">
          <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-4">
            Коммерция
          </h3>
          <MetricBar label="Конверсия" value={overview.conversionRate} color="success" />
          <MetricBar label="Эскалации" value={overview.escalationRate} color="warning" className="mt-3" />
        </div>
      </div>
    </div>
  );
});