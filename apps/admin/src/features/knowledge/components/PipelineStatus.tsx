import { cn } from '@/shared/lib/utils';
import type { DocumentStage } from '../api/knowledge-api';
import { STAGE_LABELS, STAGE_ORDER, formatChunkProgress, type RowState } from '../lib/pipeline';

/**
 * Статус обработки документа: этапы, полоса прогресса, «173 / 248 chunks»
 * и причина ошибки конкретного этапа. Только отображает RowState —
 * ничего не считает по локальным таймерам.
 */
export function PipelineStatus({ state }: { state: RowState }) {
  const chunks = formatChunkProgress(state.current, state.total);
  const failed = state.stage === 'failed';
  const currentIndex = failed
    ? STAGE_ORDER.indexOf(state.failedStage ?? 'uploaded')
    : STAGE_ORDER.indexOf(state.stage);

  return (
    <div className="space-y-1.5 min-w-55">
      <div className="flex items-center gap-2 text-xs font-medium">
        <span
          className={cn(
            'inline-flex items-center px-2.5 py-0.5 rounded-full',
            failed && 'bg-red-100 text-red-800',
            state.stage === 'ready' && 'bg-green-100 text-green-800',
            state.isActive && 'bg-blue-100 text-blue-800',
          )}
        >
          <span
            className={cn(
              'w-1.5 h-1.5 rounded-full mr-1.5',
              failed && 'bg-red-500',
              state.stage === 'ready' && 'bg-green-500',
              state.isActive && 'bg-blue-500 animate-pulse',
            )}
          />
          {failed
            ? `Ошибка: ${STAGE_LABELS[state.failedStage ?? 'failed']}`
            : STAGE_LABELS[state.stage]}
        </span>
        {chunks && <span className="text-muted-foreground tabular-nums">{chunks}</span>}
      </div>

      {(state.isActive || failed) && (
        <>
          <div
            className="h-1.5 w-full rounded-full bg-muted overflow-hidden"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={state.percent}
          >
            <div
              className={cn(
                'h-full rounded-full transition-all duration-500',
                failed ? 'bg-red-500' : 'bg-blue-500',
              )}
              style={{ width: `${Math.max(0, Math.min(100, state.percent))}%` }}
            />
          </div>
          <StageDots current={currentIndex} failed={failed} />
        </>
      )}
    </div>
  );
}

function StageDots({ current, failed }: { current: number; failed: boolean }) {
  const steps: DocumentStage[] = STAGE_ORDER.filter((s) => s !== 'ready');
  return (
    <ol className="flex items-center gap-1 text-[10px] text-muted-foreground">
      {steps.map((step, i) => (
        <li
          key={step}
          className={cn(
            'px-1 rounded',
            i < current && 'text-foreground',
            i === current && (failed ? 'text-red-600 font-semibold' : 'text-blue-600 font-semibold'),
          )}
        >
          {STAGE_LABELS[step]}
          {i < steps.length - 1 && <span className="ml-1 opacity-40">›</span>}
        </li>
      ))}
    </ol>
  );
}
