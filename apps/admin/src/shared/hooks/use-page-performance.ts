'use client';

import { useEffect, useRef } from 'react';
import { recordPageLoad, getMaxApiDurationInWindow } from '@/shared/lib/performance-metrics';

/**
 * Измеряет время от монтирования страницы до момента, когда её основные
 * данные загружены (переход isLoading: true → false), и пишет результат
 * в performance-metrics (доступно в консоли через window.__perfMetrics).
 *
 * Дополнительно оценивает, сколько из этого времени ушло на ожидание
 * API (по завершившимся в этом окне API-запросам), а сколько — на всё
 * остальное (React-рендер, планирование запросов и т.п.), чтобы можно
 * было отличить задержку React от задержки API, как требует ТЗ.
 *
 * Использование в компоненте страницы:
 *   const { data, isLoading } = useSomething();
 *   usePagePerformance('agents', isLoading);
 *
 * Записывается только первый переход в готовое состояние — повторные
 * рефетчи (refetchInterval, invalidateQueries и т.п.) не искажают
 * метрику первоначальной загрузки страницы.
 */
export function usePagePerformance(pageName: string, isLoading: boolean) {
  const startRef = useRef<number | null>(null);
  const startDateRef = useRef<number | null>(null);
  const recordedRef = useRef(false);

  if (startRef.current === null) {
    startRef.current = typeof performance !== 'undefined' ? performance.now() : Date.now();
    startDateRef.current = Date.now();
  }

  useEffect(() => {
    if (isLoading || recordedRef.current || startRef.current === null || startDateRef.current === null) {
      return;
    }

    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const durationMs = now - startRef.current;
    const endDate = Date.now();

    // Оценка задержки API: самый долгий из запросов, завершившихся в
    // течение этого окна загрузки страницы. Приближение, а не точная
    // привязка к конкретным запросам конкретной страницы — но этого
    // достаточно, чтобы понять, доминирует сеть или React.
    const apiWaitMs = Math.min(durationMs, getMaxApiDurationInWindow(startDateRef.current, endDate));
    const reactMs = Math.max(0, durationMs - apiWaitMs);

    recordPageLoad({ page: pageName, durationMs, apiWaitMs, reactMs, timestamp: Date.now() });
    recordedRef.current = true;
  }, [isLoading, pageName]);
}
