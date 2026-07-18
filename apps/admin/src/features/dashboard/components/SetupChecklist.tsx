// ============================================================
// src/features/dashboard/components/SetupChecklist.tsx
// ============================================================

import { Card, CardContent, CardHeader, CardTitle, Badge } from '@/shared/components/ui';
import { cn } from '@/shared/lib/utils';
import { Check } from 'lucide-react';

export function SetupChecklist() {
  const items = [
    { label: 'LLM-провайдер настроен', done: true },
    { label: 'Prompt template создан', done: true },
    { label: 'Агент активен', done: true },
    { label: 'База знаний загружена', done: false },
    { label: 'API-ключ выпущен', done: false },
    { label: 'Домен добавлен', done: false },
  ];

  const doneCount = items.filter((item) => item.done).length;
  const total = items.length;
  const progress = Math.round((doneCount / total) * 100);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Состояние настройки
        </CardTitle>
      </CardHeader>
      <CardContent>
        <div className="space-y-3">
          {items.map((item) => (
            <div
              key={item.label}
              className={cn(
                'flex items-center gap-3 py-2 border-b last:border-0',
                item.done && 'opacity-60'
              )}
            >
              <div
                className={cn(
                  'w-5 h-5 rounded border flex items-center justify-center flex-shrink-0 transition-colors',
                  item.done ? 'bg-green-500 border-green-500 text-white' : 'border-muted'
                )}
              >
                {item.done && <Check className="w-3 h-3" />}
              </div>
              <span className={cn('text-sm', item.done && 'line-through text-muted-foreground')}>
                {item.label}
              </span>
              {item.done && (
                <Badge variant="success" className="ml-auto">Готово</Badge>
              )}
            </div>
          ))}

          <div className="pt-2">
            <div className="flex justify-between text-xs text-muted-foreground">
              <span>Настройка выполнена на {progress}%</span>
              <span>
                {doneCount} из {total} шагов
              </span>
            </div>
            <div className="w-full h-1.5 bg-muted rounded-full mt-1 overflow-hidden">
              <div
                className="h-full bg-primary rounded-full transition-all duration-300"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}