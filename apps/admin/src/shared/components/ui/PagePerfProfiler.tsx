'use client';

import { Profiler, type ProfilerOnRenderCallback, type ReactNode } from 'react';
import { recordRender } from '@/shared/lib/performance-metrics';

interface PagePerfProfilerProps {
  /** Идентификатор страницы — должен совпадать с именем в usePagePerformance. */
  id: string;
  children: ReactNode;
}

/**
 * Оборачивает содержимое страницы во встроенный React <Profiler>, чтобы
 * автоматически собирать статистику re-render (ТЗ: "проверить React
 * render/re-render на тяжёлых страницах") без ручной сессии в React
 * DevTools. Данные пишутся в тот же performance-metrics.ts и видны через
 * window.__perfMetrics.getRenderSummary() / printMetricsReport().
 *
 * Не заменяет визуальный flamegraph DevTools Profiler (не покажет, какой
 * именно дочерний компонент виноват), но даёт то же самое, что и для
 * API/страниц — количественный сигнал без ручной сессии профилирования.
 */
export function PagePerfProfiler({ id, children }: PagePerfProfilerProps) {
  const handleRender: ProfilerOnRenderCallback = (profileId, phase, actualDuration, baseDuration) => {
    recordRender({
      page: profileId,
      phase,
      actualDurationMs: actualDuration,
      baseDurationMs: baseDuration,
      timestamp: Date.now(),
    });
  };

  return (
    <Profiler id={id} onRender={handleRender}>
      {children}
    </Profiler>
  );
}
