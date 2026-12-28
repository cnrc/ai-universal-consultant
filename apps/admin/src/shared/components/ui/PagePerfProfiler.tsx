'use client';

import { Profiler, type ProfilerOnRenderCallback, type ReactNode } from 'react';
import { isPerfMetricsEnabled, recordRender } from '@/shared/lib/performance-metrics';

interface PagePerfProfilerProps {
  /** Идентификатор страницы — должен совпадать с именем в usePagePerformance. */
  id: string;
  children: ReactNode;
}

/**
 * Оборачивает содержимое страницы во встроенный React <Profiler>, чтобы
 * автоматически собирать статистику re-render. В production без явно
 * включённых метрик Profiler не монтируется, чтобы не тратить время на
 * колбэки на каждом рендере.
 */
export function PagePerfProfiler({ id, children }: PagePerfProfilerProps) {
  if (!isPerfMetricsEnabled()) {
    return <>{children}</>;
  }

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
