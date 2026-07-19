import { Card, CardContent } from '@/shared/components/ui';
import { Bot, Database, Tag, Key } from 'lucide-react';

interface StatsGridProps {
  items: {
    label: string;
    value: number;
    sub?: string;
  }[];
}

const ICON_MAP = {
  'Активные агенты': Bot,
  'Документов в базе': Database,
  'Позиций в прайсе': Tag,
  'API-ключей': Key,
};

export function StatsGrid({ items }: StatsGridProps) {
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
      {items.map((item) => {
        const Icon = ICON_MAP[item.label as keyof typeof ICON_MAP] || Bot;
        return (
          <Card key={item.label}>
            <CardContent className="pt-6">
              <div className="flex justify-between items-start">
                <Icon className="w-5 h-5 text-muted-foreground" />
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