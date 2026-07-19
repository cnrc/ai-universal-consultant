// src/features/analytics/components/OverviewTab.tsx
import { MessageSquare, Users, TrendingUp, AlertCircle } from 'lucide-react';
import { AnalyticsOverview, DailyData } from '../hooks/use-analytics';
import { StatsCard } from './StatsCard';
import { MetricBar } from './MetricBar';

interface OverviewTabProps {
  overview: AnalyticsOverview;
  dailyData: DailyData[];
}

export function OverviewTab({ overview, dailyData }: OverviewTabProps) {
  const maxRequests = Math.max(...dailyData.map((d) => d.requests));

  return (
    <div className="space-y-6">
      {/* Stats Grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <StatsCard
          label="Всего запросов"
          value={overview.totalRequests.toLocaleString()}
          icon={<MessageSquare className="w-5 h-5" />}
          change={{ value: 12.3, direction: 'up' }}
        />
        <StatsCard
          label="Успешных ответов"
          value={`${overview.successRate}%`}
          icon={<TrendingUp className="w-5 h-5" />}
          change={{ value: 2.3, direction: 'up' }}
        />
        <StatsCard
          label="Сбоев ботов"
          value={`${overview.errorRate}%`}
          icon={<AlertCircle className="w-5 h-5" />}
          change={{ value: 0.7, direction: 'down' }}
        />
        <StatsCard
          label="Эскалаций"
          value={`${overview.escalationRate}%`}
          icon={<Users className="w-5 h-5" />}
          change={{ value: 1.1, direction: 'down' }}
        />
      </div>

      {/* Daily Chart */}
      <div className="border rounded-lg p-4">
        <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-4">
          Динамика запросов
        </h3>
        <div className="flex items-end gap-2 h-40">
          {dailyData.map((day) => {
            const height = (day.requests / maxRequests) * 100;
            const errorHeight = (day.errors / maxRequests) * 100;
            return (
              <div key={day.date} className="flex-1 flex flex-col items-center gap-1">
                <div className="w-full flex flex-col items-center gap-0.5">
                  <div
                    className="w-2 bg-red-500 rounded-sm transition-all"
                    style={{ height: `${errorHeight * 0.3}px`, minHeight: '2px' }}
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
        <div className="flex justify-center gap-4 mt-3 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <span className="w-3 h-3 bg-primary rounded-sm" />
            Запросы
          </span>
          <span className="flex items-center gap-1">
            <span className="w-3 h-3 bg-red-500 rounded-sm" />
            Ошибки
          </span>
        </div>
      </div>

      {/* Metrics */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="border rounded-lg p-4">
          <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-4">
            Коммерческие показатели
          </h3>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <div className="text-sm text-muted-foreground">Успешных покупок</div>
              <div className="text-2xl font-bold">{overview.conversions.toLocaleString()}</div>
            </div>
            <div>
              <div className="text-sm text-muted-foreground">Конверсия</div>
              <div className="text-2xl font-bold text-green-600">{overview.conversionRate}%</div>
            </div>
          </div>
        </div>

        <div className="border rounded-lg p-4">
          <h3 className="text-sm font-medium text-muted-foreground uppercase tracking-wider mb-4">
            Общие метрики
          </h3>
          <div className="space-y-3">
            <MetricBar
              label="Успешность"
              value={overview.successRate}
              color="success"
            />
            <MetricBar
              label="Сбои"
              value={overview.errorRate}
              color="danger"
            />
            <MetricBar
              label="Эскалации"
              value={overview.escalationRate}
              color="warning"
            />
          </div>
        </div>
      </div>
    </div>
  );
}