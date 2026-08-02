'use client';

import { useState } from 'react';
import { AlertTriangle, CheckCircle, Clock, MessageSquare } from 'lucide-react';
import { Card, CardContent, Button, Badge, Textarea, Label } from '@/shared/components/ui';
import { useToast } from '@/shared/hooks/use-toast';
import { extractApiErrorMessage } from '@/shared/lib/schemas';
import type { EscalationEvent } from '../api/escalations-api';

const STATUS_MAP: Record<
  EscalationEvent['status'],
  { label: string; variant: 'default' | 'secondary' | 'warning' | 'success' | 'destructive'; icon: React.ReactNode }
> = {
  open: { label: 'Открыта', variant: 'destructive', icon: <AlertTriangle className="w-3 h-3" /> },
  in_progress: { label: 'В работе', variant: 'warning', icon: <Clock className="w-3 h-3" /> },
  resolved: { label: 'Закрыта', variant: 'success', icon: <CheckCircle className="w-3 h-3" /> },
  cancelled: { label: 'Отменена', variant: 'secondary', icon: null },
};

interface EscalationCardProps {
  escalation: EscalationEvent;
  onResolve: (id: string, notes?: string) => Promise<void>;
  isResolving: boolean;
}

export function EscalationCard({ escalation, onResolve, isResolving }: EscalationCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [notes, setNotes] = useState('');
  const [confirming, setConfirming] = useState(false);
  const { error } = useToast();

  const status = STATUS_MAP[escalation.status];
  const canResolve = escalation.status === 'open' || escalation.status === 'in_progress';

  const handleResolve = async () => {
    try {
      await onResolve(escalation.id, notes || undefined);
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось закрыть эскалацию'));
    } finally {
      setConfirming(false);
    }
  };

  return (
    <Card className="hover:border-accent transition-colors">
      <CardContent className="p-4 space-y-3">
        {/* Шапка */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <Badge variant={status.variant} className="inline-flex items-center gap-1">
                {status.icon}
                {status.label}
              </Badge>
              <span className="text-xs text-muted-foreground font-mono">
                #{escalation.id.slice(0, 8)}
              </span>
              <span className="text-xs text-muted-foreground">
                {new Date(escalation.created_at).toLocaleString('ru-RU', {
                  day: '2-digit',
                  month: '2-digit',
                  year: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </span>
            </div>

            {escalation.reason && (
              <p className="mt-1.5 text-sm text-foreground">{escalation.reason}</p>
            )}

            {escalation.resolution_notes && (
              <div className="mt-1.5 flex items-start gap-1.5 text-xs text-muted-foreground">
                <MessageSquare className="w-3 h-3 mt-0.5 shrink-0" />
                <span>{escalation.resolution_notes}</span>
              </div>
            )}
          </div>

          {canResolve && (
            <Button size="sm" variant="outline" onClick={() => setExpanded(!expanded)}>
              {expanded ? 'Отмена' : 'Закрыть'}
            </Button>
          )}
        </div>

        {/* Форма закрытия */}
        {expanded && canResolve && (
          <div className="border-t pt-3 space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor={`notes-${escalation.id}`} className="text-xs">
                Комментарий (необязательно)
              </Label>
              <Textarea
                id={`notes-${escalation.id}`}
                placeholder="Опишите, как была решена проблема..."
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="min-h-16 text-sm resize-none"
              />
            </div>

            {confirming ? (
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground">Закрыть эскалацию?</span>
                <Button size="sm" variant="destructive" onClick={handleResolve} disabled={isResolving}>
                  {isResolving ? 'Закрываем...' : 'Да, закрыть'}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                  Отмена
                </Button>
              </div>
            ) : (
              <Button size="sm" onClick={() => setConfirming(true)}>
                <CheckCircle className="w-3.5 h-3.5 mr-1.5" />
                Подтвердить закрытие
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}