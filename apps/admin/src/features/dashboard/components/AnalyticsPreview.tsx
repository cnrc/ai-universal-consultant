'use client';

import { useRouter } from 'next/navigation';
import { Card, CardContent, CardHeader, CardTitle, Skeleton } from '@/shared/components/ui';
import { Icon, type IconName } from '@/shared/components/ui/Icons';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';

interface AnalyticsPreviewProps {
  data?: {
    totalRequests: number;
    successRate: number;
    errorRate: number;
    conversions: number;
    activeChats: number;
    escalationChats: number;
    totalOrders: number;
  };
  isLoading?: boolean;
}

interface AnalyticsItem {
  label: string;
  value: string | number;
  icon: IconName;
}

export function AnalyticsPreview({ data, isLoading }: AnalyticsPreviewProps) {
  const router = useRouter();
  const { isAdmin, hasCapability } = useAuth();
  const canOpenAnalyticsPage = isAdmin || hasCapability(CAPABILITIES.ANALYTICS_READ);

  const safeData = {
    totalRequests: data?.totalRequests ?? 0,
    successRate: data?.successRate ?? 0,
    errorRate: data?.errorRate ?? 0,
    conversions: data?.conversions ?? 0,
    activeChats: data?.activeChats ?? 0,
    escalationChats: data?.escalationChats ?? 0,
    totalOrders: data?.totalOrders ?? 0,
  };

  // Для админа — показываем общую аналитику
  const adminItems: AnalyticsItem[] = [
    { label: 'Запросов', value: safeData.totalRequests.toLocaleString(), icon: 'TrendingUp' },
    { label: 'Успешность', value: `${safeData.successRate}%`, icon: 'TrendingUp' },
    { label: 'Сбои', value: `${safeData.errorRate}%`, icon: 'AlertCircle' },
    { label: 'Покупок', value: safeData.conversions.toLocaleString(), icon: 'ShoppingBag' },
  ];

  // Для менеджера — показываем метрики по его ботам
  const managerItems: AnalyticsItem[] = [
    { label: 'Активные чаты', value: safeData.activeChats, icon: 'MessageSquare' },
    { label: 'Эскалации', value: safeData.escalationChats, icon: 'AlertCircle' },
    { label: 'Заказов', value: safeData.totalOrders.toLocaleString(), icon: 'ShoppingBag' },
    { label: 'Запросов', value: safeData.totalRequests.toLocaleString(), icon: 'TrendingUp' },
  ];

  const items = isAdmin ? adminItems : managerItems;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          {isAdmin ? 'Аналитика' : 'Статистика ботов'}
        </CardTitle>
        {canOpenAnalyticsPage && (
          <button
            className="text-xs text-primary hover:underline"
            onClick={() => router.push('/analytics')}
          >
            Подробнее →
          </button>
        )}
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="grid grid-cols-2 gap-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="flex items-center gap-2 p-2 rounded-lg bg-muted/30">
                <Skeleton className="w-4 h-4 rounded shrink-0" />
                <div className="space-y-1.5 flex-1">
                  <Skeleton className="h-4 w-12" />
                  <Skeleton className="h-3 w-16" />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-3">
            {items.map((item) => (
              <div key={item.label} className="flex items-center gap-2 p-2 rounded-lg bg-muted/30">
                <div className="text-muted-foreground">
                  <Icon name={item.icon} size={16} />
                </div>
                <div>
                  <div className="text-sm font-semibold">{item.value}</div>
                  <div className="text-xs text-muted-foreground">{item.label}</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}