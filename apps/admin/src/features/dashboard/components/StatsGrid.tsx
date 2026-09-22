'use client';

import { Card, CardContent, Skeleton } from '@/shared/components/ui';
import { Icon, type IconName } from '@/shared/components/ui/Icons';

interface StatsGridProps {
  items: {
    label: string;
    value: number;
    sub?: string;
  }[];
  isLoading?: boolean;
}

const ICON_MAP: Record<string, IconName> = {
  'Активные агенты': 'Bot',
  'Документов в базе': 'Database',
  'Позиций в прайсе': 'Tag',
  'API-ключей': 'Key',
};

export function StatsGrid({ items, isLoading }: StatsGridProps) {
  if (isLoading) {
    return (
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Card key={i}>
            <CardContent className="pt-6 space-y-3">
              <Skeleton className="h-5 w-5 rounded" />
              <Skeleton className="h-8 w-16" />
              <Skeleton className="h-4 w-28" />
              <Skeleton className="h-3 w-20" />
            </CardContent>
          </Card>
        ))}
      </div>
    );
  }

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
      {items.map((item) => {
        const iconName = ICON_MAP[item.label] || 'Bot';
        return (
          <Card key={item.label}>
            <CardContent className="pt-6">
              <div className="flex justify-between items-start">
                <Icon name={iconName} size={20} className="text-muted-foreground" />
              </div>
              <div className="text-3xl font-bold mt-2">{item.value}</div>
              <div className="text-sm text-muted-foreground">{item.label}</div>
              {item.sub && (
                <div className="text-xs text-muted-foreground/70">{item.sub}</div>
              )}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}