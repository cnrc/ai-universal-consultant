// ============================================================
// src/features/dashboard/components/QuickActions.tsx
// ============================================================

import Link from 'next/link';
import { Card, CardContent, CardHeader, CardTitle, Icons } from '@/shared/components/ui';

export function QuickActions() {
  const actions = [
    { label: 'Создать агента', desc: 'Настроить нового ИИ-консультанта', icon: <Icons.Bot size={18} />, href: '/agents' },
    { label: 'Загрузить документ', desc: 'Пополнить базу знаний', icon: <Icons.Upload size={18} />, href: '/knowledge' },
    { label: 'Добавить позицию прайса', desc: 'Товар, услуга или цена', icon: <Icons.Tag size={18} />, href: '/pricing' },
    { label: 'Выпустить API-ключ', desc: 'Для встраивания виджета', icon: <Icons.Grid size={18} />, href: '/widget' },
  ];

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Быстрые действия
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {actions.map((action) => (
          <Link
            key={action.label}
            href={action.href}
            className="flex items-center gap-3 p-3 rounded-lg border hover:border-primary transition-colors"
          >
            <div className="w-9 h-9 rounded-md bg-primary/10 text-primary flex items-center justify-center flex-shrink-0">
              {action.icon}
            </div>
            <div className="text-left">
              <div className="font-medium text-sm">{action.label}</div>
              <div className="text-xs text-muted-foreground">{action.desc}</div>
            </div>
          </Link>
        ))}
      </CardContent>
    </Card>
  );
}