// src/features/analytics/components/StatsCard.tsx
import { ReactNode } from 'react';
import { Card, CardContent } from '@/shared/components/ui';
import { cn } from '@/shared/lib/utils';

interface StatsCardProps {
  label: string;
  value: string | number;
  icon?: ReactNode;
  change?: {
    value: number;
    direction: 'up' | 'down';
  };
  className?: string;
}

export function StatsCard({ label, value, icon, change, className }: StatsCardProps) {
  return (
    <Card className={cn(className)}>
      <CardContent className="pt-6">
        <div className="flex justify-between items-start">
          <div className="text-muted-foreground text-sm">{label}</div>
          {icon && <div className="text-muted-foreground">{icon}</div>}
        </div>
        <div className="text-3xl font-bold mt-2">{value}</div>
        {change && (
          <div
            className={cn(
              'text-xs font-medium mt-1',
              change.direction === 'up' ? 'text-green-600' : 'text-red-600'
            )}
          >
            {change.direction === 'up' ? '↑' : '↓'} {Math.abs(change.value)}%
          </div>
        )}
      </CardContent>
    </Card>
  );
}