// ============================================================
// src/features/dashboard/components/StatsGrid.tsx
// ============================================================

import { Card, CardContent, Icons } from '@/shared/components/ui';

export function StatsGrid() {
  const stats = [
    { label: 'Активные агенты', value: '3', sub: 'из 4 созданных', icon: <Icons.Bot size={20} className="text-muted-foreground" /> },
    { label: 'Документов в базе', value: '128', sub: 'проиндексировано', icon: <Icons.Db size={20} className="text-muted-foreground" /> },
    { label: 'Позиций в прайсе', value: '342', sub: 'товары и услуги', icon: <Icons.Tag size={20} className="text-muted-foreground" /> },
    { label: 'API-ключей', value: '1', sub: 'для виджета сайта', icon: <Icons.Cpu size={20} className="text-muted-foreground" /> },
  ];

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
      {stats.map((item, index) => (
        <Card key={index}>
          <CardContent className="pt-6">
            <div className="flex justify-between items-start">
              {item.icon}
            </div>
            <div className="text-3xl font-bold mt-2">{item.value}</div>
            <div className="text-sm text-muted-foreground">{item.label}</div>
            {item.sub && (
              <div className="text-xs text-muted-foreground/70">{item.sub}</div>
            )}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}