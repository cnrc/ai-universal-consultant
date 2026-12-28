'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useToast } from '@/shared/hooks/use-toast';
import { tasksApi, type OperationItem, type OperationsOverview } from '../api/tasks-api';
import { detectTransitions, nextPollDelay } from '../lib/backoff';
import { queryKeys } from '@/shared/lib/query-keys';

export const OPERATIONS_QUERY_KEY = queryKeys.tasks.root;

interface BackgroundTasksContextValue {
  active: OperationItem[];
  recent: OperationItem[];
  /** Операции документов по id документа — для строк таблицы Knowledge. */
  documentOps: Map<string, OperationItem>;
  isLoading: boolean;
  isError: boolean;
  /** Сбросить backoff и опросить сейчас (после загрузки/действия пользователя). */
  pollNow: () => void;
}

const EMPTY: OperationItem[] = [];
const BackgroundTasksContext = createContext<BackgroundTasksContextValue | null>(null);

/**
 * Единственный источник опроса фоновых операций. Смонтирован в layout
 * дашборда, поэтому переживает навигацию между страницами: уход со страницы
 * Knowledge не останавливает ни задачу (она на сервере), ни слежение за ней.
 *
 * Состояние UI определяется ответом сервера. Интервал опроса растёт по
 * backoff, пока ничего не меняется, и опрос полностью останавливается, когда
 * активных операций нет. Список документов не опрашивается: он
 * перезапрашивается один раз, когда операция завершилась или появилась новая.
 */
export function BackgroundTasksProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();
  const { success, error } = useToast();

  const unchangedRef = useRef(0);
  const revisionRef = useRef<string | null>(null);
  const prevSnapshotRef = useRef<OperationsOverview | null>(null);

  const queryKey = useMemo(
    () => queryKeys.tasks.overview(currentTenantId),
    [currentTenantId],
  );

  // Смена организации — это другой набор операций: backoff и «предыдущий
  // снимок» не должны переноситься между тенантами.
  useEffect(() => {
    unchangedRef.current = 0;
    revisionRef.current = null;
    prevSnapshotRef.current = null;
  }, [currentTenantId]);

  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await tasksApi.getOverview(signal);
      if (data.revision === revisionRef.current) unchangedRef.current += 1;
      else unchangedRef.current = 0;
      revisionRef.current = data.revision;
      return data;
    },
    enabled: !isAdmin || !!currentTenantId,
    staleTime: 0,
    // Вернулись на вкладку — один актуализирующий запрос.
    refetchOnWindowFocus: true,
    // Скрытая вкладка не опрашивается.
    refetchIntervalInBackground: false,
    refetchInterval: (q) =>
      nextPollDelay((q.state.data?.active.length ?? 0) > 0, unchangedRef.current),
  });

  const data = query.data;

  useEffect(() => {
    if (!data) return;
    const transitions = detectTransitions(prevSnapshotRef.current, data);
    prevSnapshotRef.current = data;

    for (const op of transitions.completed) {
      success(`Готово: ${op.title}`);
    }
    for (const op of transitions.failed) {
      error(`Ошибка: ${op.title}`);
    }

    const touchesDocuments = [...transitions.settledIds, ...transitions.newIds].some(
      (id) => id.startsWith('doc:'),
    );
    if (touchesDocuments) {
      queryClient.invalidateQueries({ queryKey: queryKeys.knowledge.documentsRoot });
    }

    const finishedImports = [...transitions.completed, ...transitions.failed].filter(
      (op) => op.kind === 'price_import',
    );
    if (finishedImports.length > 0) {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.root });
      queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
    }
  }, [data, queryClient, success, error]);

  const pollNow = useCallback(() => {
    unchangedRef.current = 0;
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.root });
  }, [queryClient]);

  const value = useMemo<BackgroundTasksContextValue>(() => {
    const active = data?.active ?? EMPTY;
    const recent = data?.recent ?? EMPTY;
    const documentOps = new Map<string, OperationItem>();
    // recent раньше active: активная операция документа важнее старой записи.
    for (const op of [...recent, ...active]) {
      if (op.document_id) documentOps.set(op.document_id, op);
    }
    return {
      active,
      recent,
      documentOps,
      isLoading: query.isLoading,
      isError: query.isError,
      pollNow,
    };
  }, [data, query.isLoading, query.isError, pollNow]);

  return (
    <BackgroundTasksContext.Provider value={value}>
      {children}
    </BackgroundTasksContext.Provider>
  );
}

export function useBackgroundTasks(): BackgroundTasksContextValue {
  const ctx = useContext(BackgroundTasksContext);
  if (!ctx) {
    throw new Error('useBackgroundTasks must be used within BackgroundTasksProvider');
  }
  return ctx;
}
