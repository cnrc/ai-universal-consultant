import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui';
import { TrendingUp, AlertCircle, ShoppingBag } from 'lucide-react';

interface AnalyticsPreviewProps {
  data: {
    totalRequests: number;
    successRate: number;
    errorRate: number;
    conversions: number;
  };
}

export function AnalyticsPreview({ data }: AnalyticsPreviewProps) {
  const items = [
    { label: 'Запросов', value: data.totalRequests.toLocaleString(), icon: <TrendingUp className="w-4 h-4" /> },
    { label: 'Успешность', value: `${data.successRate}%`, icon: <TrendingUp className="w-4 h-4 text-green-500" /> },
    { label: 'Сбои', value: `${data.errorRate}%`, icon: <AlertCircle className="w-4 h-4 text-red-500" /> },
    { label: 'Покупок', value: data.conversions.toLocaleString(), icon: <ShoppingBag className="w-4 h-4" /> },
  ];

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Аналитика
        </CardTitle>
        <button className="text-xs text-primary hover:underline" onClick={() => window.location.href = '/analytics'}>
          Подробнее →
        </button>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-2 gap-3">
          {items.map((item) => (
            <div key={item.label} className="flex items-center gap-2 p-2 rounded-lg bg-muted/30">
              <div className="text-muted-foreground">{item.icon}</div>
              <div>
                <div className="text-sm font-semibold">{item.value}</div>
                <div className="text-xs text-muted-foreground">{item.label}</div>
              </div>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}