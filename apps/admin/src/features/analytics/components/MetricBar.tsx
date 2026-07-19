// src/features/analytics/components/MetricBar.tsx
import { cn } from '@/shared/lib/utils';

interface MetricBarProps {
  label: string;
  value: number;
  max?: number;
  color?: 'success' | 'danger' | 'warning' | 'info';
  className?: string;
}

const COLOR_MAP: Record<NonNullable<MetricBarProps['color']>, string> = {
  success: 'bg-green-500',
  danger: 'bg-red-500',
  warning: 'bg-yellow-500',
  info: 'bg-blue-500',
};

export function MetricBar({
  label,
  value,
  max = 100,
  color = 'info',
  className,
}: MetricBarProps) {
  const percentage = Math.min((value / max) * 100, 100);

  return (
    <div className={cn('space-y-1', className)}>
      <div className="flex justify-between text-sm">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-medium">{value}%</span>
      </div>
      <div className="w-full h-2 bg-muted rounded-full overflow-hidden">
        <div
          className={cn('h-full rounded-full transition-all duration-500', COLOR_MAP[color])}
          style={{ width: `${percentage}%` }}
        />
      </div>
    </div>
  );
}