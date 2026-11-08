import { useCallback, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { knowledgeApi, type KnowledgeDocument } from '../api/knowledge-api';
import { KNOWLEDGE_QUERY_KEY } from '../api/query-keys';
import { mergeUpdatedDocument } from '../lib/documents-cache';
import { useBackgroundTasks } from '@/features/tasks/providers/BackgroundTasksProvider';
import { useToast } from '@/shared/hooks/use-toast';
import { extractApiErrorMessage } from '@/shared/lib/schemas';

export type PipelineAction = 'retry' | 'reparse' | 'revectorize' | 'delete';

const RUNNERS: Record<
  Exclude<PipelineAction, 'delete'>,
  { call: (id: string) => Promise<KnowledgeDocument>; ok: string; fail: string }
> = {
  retry: {
    call: knowledgeApi.retryDocument,
    ok: 'Обработка перезапущена с этапа ошибки',
    fail: 'Не удалось повторить обработку',
  },
  reparse: {
    call: knowledgeApi.reparseDocument,
    ok: 'Документ отправлен на повторный парсинг',
    fail: 'Не удалось запустить повторный парсинг',
  },
  revectorize: {
    call: knowledgeApi.revectorizeDocument,
    ok: 'Запущена повторная векторизация',
    fail: 'Не удалось запустить векторизацию',
  },
};

/**
 * Действия над документом. Результат точечно кладётся в кэш списка
 * (setQueryData) — без перезапроса всего списка — и сбрасывает backoff
 * опроса операций, чтобы новый прогресс появился сразу.
 */
export function useDocumentActions() {
  const queryClient = useQueryClient();
  const { pollNow } = useBackgroundTasks();
  const { success, error } = useToast();
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set());

  const isPending = useCallback(
    (id: string, action?: string) =>
      action ? pending.has(`${id}:${action}`) : [...pending].some((k) => k.startsWith(`${id}:`)),
    [pending],
  );

  const run = useCallback(
    async (action: Exclude<PipelineAction, 'delete'>, id: string) => {
      const key = `${id}:${action}`;
      setPending((prev) => new Set(prev).add(key));
      try {
        const updated = await RUNNERS[action].call(id);
        // Слияние, а не замена: клиентские поля (organization_id и др.)
        // не приходят от API, но нужны таблице.
        queryClient.setQueriesData<KnowledgeDocument[]>(
          { queryKey: KNOWLEDGE_QUERY_KEY },
          (old) => mergeUpdatedDocument(old, updated),
        );
        success(RUNNERS[action].ok);
        pollNow();
      } catch (err) {
        error(extractApiErrorMessage(err, RUNNERS[action].fail));
      } finally {
        setPending((prev) => {
          const next = new Set(prev);
          next.delete(key);
          return next;
        });
      }
    },
    [queryClient, pollNow, success, error],
  );

  return { run, isPending };
}
