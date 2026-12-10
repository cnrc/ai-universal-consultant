'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { Activity, AlertCircle, CheckCircle2, Loader2, RotateCw } from 'lucide-react';
import { cn } from '@/shared/lib/utils';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { useBackgroundTasks } from '../providers/BackgroundTasksProvider';
import { useDocumentActions } from '@/features/knowledge/hooks/use-document-actions';
import { STAGE_LABELS, formatChunkProgress } from '@/features/knowledge/lib/pipeline';
import type { DocumentStage } from '@/features/knowledge/api/knowledge-api';
import type { OperationItem } from '../api/tasks-api';

type Tab = 'active' | 'done' | 'failed';

const IMPORT_STAGE_LABELS: Record<string, string> = {
  download: 'Загрузка файла',
  parse: 'Разбор файла',
  validate: 'Проверка данных',
  import_rows: 'Импорт строк',
};

function stageLabel(op: OperationItem): string {
  if (!op.stage) return op.status === 'pending' ? 'В очереди' : 'Выполняется';
  if (op.kind === 'document_indexing') {
    return STAGE_LABELS[op.stage as DocumentStage] ?? op.stage;
  }
  return IMPORT_STAGE_LABELS[op.stage] ?? 'Выполняется';
}

function formatTime(iso?: string | null): string {
  if (!iso) return '';
  return new Date(iso).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/**
 * Единый список фоновых операций: активные, завершённые, с ошибкой.
 * Живёт в шапке дашборда, поэтому доступен с любой страницы, а закрытие
 * панели или навигация не влияют на выполнение задач.
 */
export function TaskCenter() {
  const { active, recent } = useBackgroundTasks();
  const { isAdmin, hasCapability } = useAuth();
  const canWrite = isAdmin || hasCapability(CAPABILITIES.KNOWLEDGE_WRITE);
  const actions = useDocumentActions();

  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>('active');
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const done = recent.filter((o) => o.status === 'completed');
  const failed = recent.filter((o) => o.status === 'failed');
  const lists: Record<Tab, OperationItem[]> = { active: active, done, failed };
  const items = lists[tab];

  const tabs: { id: Tab; label: string; count: number }[] = [
    { id: 'active', label: 'Активные', count: active.length },
    { id: 'done', label: 'Завершённые', count: done.length },
    { id: 'failed', label: 'Ошибки', count: failed.length },
  ];

  return (
    <div className="relative" ref={rootRef}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="relative p-2 rounded-md hover:bg-muted transition-colors"
        title="Фоновые задачи"
        aria-label={`Фоновые задачи${active.length ? `, активных: ${active.length}` : ''}`}
        aria-expanded={open}
      >
        {active.length > 0 ? (
          <Loader2 className="w-4 h-4 animate-spin text-primary" />
        ) : (
          <Activity className="w-4 h-4" />
        )}
        {active.length > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-4 h-4 px-1 rounded-full bg-primary text-primary-foreground text-[10px] leading-4 text-center">
            {active.length}
          </span>
        )}
        {active.length === 0 && failed.length > 0 && (
          <span className="absolute top-1 right-1 w-2 h-2 rounded-full bg-red-500" />
        )}
      </button>

      {open && (
        <div
          className="absolute right-0 top-full mt-2 w-95 max-w-[92vw] rounded-lg border bg-background shadow-lg z-30"
          role="dialog"
          aria-label="Центр фоновых задач"
        >
          <div className="px-4 pt-3 pb-2 border-b">
            <h3 className="text-sm font-semibold">Фоновые задачи</h3>
            <p className="text-xs text-muted-foreground">
              Обработка продолжается, даже если закрыть панель или сменить страницу
            </p>
            <div className="mt-2 flex gap-1">
              {tabs.map((t) => (
                <button
                  key={t.id}
                  onClick={() => setTab(t.id)}
                  className={cn(
                    'px-2.5 py-1 text-xs rounded-md transition-colors',
                    tab === t.id ? 'bg-primary text-primary-foreground' : 'hover:bg-muted',
                  )}
                >
                  {t.label} <span className="opacity-70">{t.count}</span>
                </button>
              ))}
            </div>
          </div>

          <ul className="max-h-95 overflow-auto divide-y">
            {items.length === 0 && (
              <li className="px-4 py-8 text-center text-sm text-muted-foreground">
                {tab === 'active'
                  ? 'Нет активных задач'
                  : tab === 'done'
                    ? 'Нет завершённых задач за последние 7 дней'
                    : 'Ошибок нет'}
              </li>
            )}
            {items.map((op) => (
              <TaskRow
                key={op.id}
                op={op}
                canRetry={canWrite && op.retryable && !!op.document_id}
                retrying={!!op.document_id && actions.isPending(op.document_id, 'retry')}
                onRetry={() => op.document_id && actions.run('retry', op.document_id)}
                onNavigate={() => setOpen(false)}
              />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function TaskRow({
  op,
  canRetry,
  retrying,
  onRetry,
  onNavigate,
}: {
  op: OperationItem;
  canRetry: boolean;
  retrying: boolean;
  onRetry: () => void;
  onNavigate: () => void;
}) {
  const isActive = op.status === 'pending' || op.status === 'processing';
  const isFailed = op.status === 'failed';
  const chunks = formatChunkProgress(op.progress_current, op.progress_total);

  return (
    <li className="px-4 py-3 space-y-1.5">
      <div className="flex items-start gap-2">
        {isActive && <Loader2 className="w-4 h-4 mt-0.5 animate-spin text-blue-500 shrink-0" />}
        {op.status === 'completed' && (
          <CheckCircle2 className="w-4 h-4 mt-0.5 text-green-600 shrink-0" />
        )}
        {isFailed && <AlertCircle className="w-4 h-4 mt-0.5 text-red-500 shrink-0" />}
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium truncate" title={op.title}>
            {op.title}
          </p>
          <p className="text-xs text-muted-foreground">
            {isFailed ? `Ошибка: ${stageLabel(op)}` : stageLabel(op)}
            {chunks && <span className="ml-2 tabular-nums">{chunks}</span>}
            {!isActive && op.finished_at && (
              <span className="ml-2">· {formatTime(op.finished_at)}</span>
            )}
          </p>
        </div>
        {op.document_id && (
          <Link
            href="/knowledge"
            onClick={onNavigate}
            className="text-xs text-primary hover:underline shrink-0"
          >
            База знаний
          </Link>
        )}
      </div>

      {isActive && (
        <div className="h-1.5 rounded-full bg-muted overflow-hidden">
          <div
            className="h-full bg-blue-500 rounded-full transition-all duration-500"
            style={{ width: `${Math.max(0, Math.min(100, op.progress_percent))}%` }}
          />
        </div>
      )}

      {isFailed && op.error_message && (
        <p className="text-xs text-red-700 bg-red-50 rounded px-2 py-1">{op.error_message}</p>
      )}

      {isFailed && canRetry && (
        <button
          onClick={onRetry}
          disabled={retrying}
          className="inline-flex items-center gap-1 text-xs font-medium px-2 py-0.5 rounded border hover:bg-muted disabled:opacity-50"
        >
          <RotateCw className={cn('w-3 h-3', retrying && 'animate-spin')} />
          Повторить
        </button>
      )}
    </li>
  );
}
