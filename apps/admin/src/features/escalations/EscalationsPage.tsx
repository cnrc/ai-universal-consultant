'use client';

import { useState } from 'react';
import { RefreshCw, CheckCircle } from 'lucide-react';
import { Card, CardContent, Button, Badge, Select, Label } from '@/shared/components/ui';
import { useEscalations } from './hooks/use-escalations';
import { useToast } from '@/shared/hooks/use-toast';
import { EscalationCard } from './components/EscalationCard';

export function EscalationsPage() {
  const [statusFilter, setStatusFilter] = useState('open');
  const { escalations, isLoading, isError, refetch, resolveEscalation, isResolving } =
    useEscalations(statusFilter || undefined);
  const { success } = useToast();

  const handleResolve = async (id: string, notes?: string) => {
    await resolveEscalation.mutateAsync({ id, notes });
    success('Эскалация закрыта');
  };

  const openCount = escalations.filter((e) => e.status === 'open').length;

  return (
    <div className="space-y-6">
      {/* Заголовок */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Эскалации</h1>
          <p className="text-sm text-muted-foreground mt-0.5">
            Запросы клиентов, требующие внимания менеджера
          </p>
        </div>
        <div className="flex items-center gap-2">
          {openCount > 0 && (
            <Badge variant="destructive" className="text-sm px-2.5 py-1">
              {openCount} открытых
            </Badge>
          )}
          <Button variant="outline" size="sm" onClick={() => refetch()}>
            <RefreshCw className="w-3.5 h-3.5 mr-1.5" />
            Обновить
          </Button>
        </div>
      </div>

      {/* Фильтр */}
      <div className="flex items-center gap-3">
        <Label className="text-sm whitespace-nowrap">Статус:</Label>
        <Select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-44"
        >
          <option value="">Все</option>
          <option value="open">Открытые</option>
          <option value="in_progress">В работе</option>
          <option value="resolved">Закрытые</option>
          <option value="cancelled">Отменённые</option>
        </Select>
      </div>

      {/* Список */}
      {isLoading && (
        <div className="flex justify-center py-12">
          <div className="animate-pulse text-muted-foreground text-sm">Загрузка...</div>
        </div>
      )}

      {isError && (
        <Card>
          <CardContent className="py-8 text-center">
            <p className="text-sm text-muted-foreground">Не удалось загрузить эскалации</p>
            <Button variant="outline" size="sm" className="mt-3" onClick={() => refetch()}>
              <RefreshCw className="w-3.5 h-3.5 mr-1.5" />
              Повторить
            </Button>
          </CardContent>
        </Card>
      )}

      {!isLoading && !isError && escalations.length === 0 && (
        <Card>
          <CardContent className="py-12 text-center">
            <CheckCircle className="w-10 h-10 text-success mx-auto mb-3" />
            <p className="text-sm font-medium">Нет эскалаций</p>
            <p className="text-xs text-muted-foreground mt-1">
              {statusFilter === 'open'
                ? 'Все запросы обработаны — отличная работа!'
                : 'Нет записей с выбранным статусом.'}
            </p>
          </CardContent>
        </Card>
      )}

      {!isLoading && escalations.length > 0 && (
        <div className="space-y-3">
          {escalations.map((escalation) => (
            <EscalationCard
              key={escalation.id}
              escalation={escalation}
              onResolve={handleResolve}
              isResolving={isResolving}
            />
          ))}
        </div>
      )}
    </div>
  );
}