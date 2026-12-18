/**
 * Лёгкий in-memory сборщик метрик производительности админ-панели.
 *
 * Не требует бэкенда и не отправляет данные никуда — только собирает их
 * в памяти вкладки браузера, чтобы можно было снять исходный профиль
 * (baseline) до оптимизаций и сравнивать после.
 *
 * В production выключен по умолчанию: ни сбор данных, ни window.__perfMetrics
 * не активируются, если явно не включено переменной окружения
 * NEXT_PUBLIC_ENABLE_PERF_METRICS=true. В dev включён всегда.
 *
 * Как посмотреть результаты:
 *   1. Открыть DevTools → Console
 *   2. Выполнить: __perfMetrics.printMetricsReport()
 *   3. Или: __perfMetrics.getPageMetricsSummary() / getApiMetricsSummary()
 *
 * В dev-режиме каждая запись дополнительно логируется через console.debug,
 * чтобы задержки были видны прямо во время работы с приложением.
 */

export type ApiTimingStatus = number | 'timeout' | 'aborted' | 'network-error';

export interface ApiTimingEntry {
  endpoint: string;
  method: string;
  durationMs: number;
  status: ApiTimingStatus;
  ok: boolean;
  timestamp: number;
}

export interface PageLoadEntry {
  page: string;
  durationMs: number;
  /**
   * Оценка времени, потраченного на ожидание сети/бэкенда в течение этого
   * замера — максимум среди длительностей API-запросов, завершившихся в
   * окне [начало, конец] загрузки страницы. Приближение (не точный трейс
   * конкретных запросов конкретной страницы), но достаточное, чтобы
   * отличить "ждали API" от "React возился с рендером".
   */
  apiWaitMs: number;
  /** durationMs − apiWaitMs, не меньше 0. */
  reactMs: number;
  timestamp: number;
}

export interface MetricSummary {
  count: number;
  avgMs: number;
  minMs: number;
  maxMs: number;
  p95Ms: number;
}

export interface RenderEntry {
  page: string;
  phase: 'mount' | 'update' | 'nested-update';
  actualDurationMs: number;
  baseDurationMs: number;
  timestamp: number;
}

const MAX_ENTRIES = 500;
const isDev = process.env.NODE_ENV !== 'production';

/**
 * Общий выключатель сбора метрик. В dev — всегда включён. В production —
 * выключен по умолчанию (метрики раскрывают внутренние URL эндпоинтов и
 * их тайминги через глобальный window всем, у кого открыт DevTools, и
 * нет смысла держать это в памяти каждой сессии реального пользователя).
 * Явно включить в production: NEXT_PUBLIC_ENABLE_PERF_METRICS=true.
 */
const metricsEnabled = isDev || process.env.NEXT_PUBLIC_ENABLE_PERF_METRICS === 'true';

export function isPerfMetricsEnabled(): boolean {
  return metricsEnabled;
}

const apiTimings: ApiTimingEntry[] = [];
const pageLoads: PageLoadEntry[] = [];
const renders: RenderEntry[] = [];

function pushBounded<T>(arr: T[], entry: T) {
  arr.push(entry);
  if (arr.length > MAX_ENTRIES) {
    arr.shift();
  }
}

export function recordApiTiming(entry: ApiTimingEntry) {
  if (!metricsEnabled) return;
  pushBounded(apiTimings, entry);
  if (isDev) {
    console.debug(
      `[api] ${entry.method} ${entry.endpoint} — ${entry.durationMs.toFixed(0)}ms (${entry.status})`
    );
  }
}

export function recordPageLoad(entry: PageLoadEntry) {
  if (!metricsEnabled) return;
  pushBounded(pageLoads, entry);
  if (isDev) {
    console.debug(
      `[page] ${entry.page} — ${entry.durationMs.toFixed(0)}ms ` +
        `(API: ${entry.apiWaitMs.toFixed(0)}ms, React: ${entry.reactMs.toFixed(0)}ms)`
    );
  }
}

/**
 * Пишется из React <Profiler onRender> — фиксирует каждый рендер/re-render
 * страницы (не только первую загрузку). "update" с высоким actualDurationMs
 * или подозрительно частые "update" без реального изменения данных — это
 * и есть кандидаты на лишние re-render, которые ТЗ просит найти.
 */
export function recordRender(entry: RenderEntry) {
  if (!metricsEnabled) return;
  pushBounded(renders, entry);
  if (isDev && entry.actualDurationMs > 16) {
    // Дольше одного кадра (16ms @ 60fps) — стоит присмотреться.
    console.debug(
      `[render] ${entry.page} — ${entry.phase} — ${entry.actualDurationMs.toFixed(1)}ms`
    );
  }
}

/**
 * Максимальная длительность среди API-запросов, завершившихся в указанном
 * окне времени (по Date.now()-меткам recordApiTiming). Используется, чтобы
 * прикинуть, сколько из времени загрузки страницы ушло на ожидание сети,
 * а не на React. Небольшой буфер (bufferMs) страхует от пограничных
 * гонок между завершением fetch и записью метрики.
 */
export function getMaxApiDurationInWindow(
  fromTs: number,
  toTs: number,
  bufferMs = 50
): number {
  let max = 0;
  for (const entry of apiTimings) {
    if (entry.timestamp >= fromTs - bufferMs && entry.timestamp <= toTs + bufferMs) {
      if (entry.durationMs > max) {
        max = entry.durationMs;
      }
    }
  }
  return max;
}

function summarize<T extends { durationMs: number }>(
  entries: T[],
  keyFn: (entry: T) => string
): Record<string, MetricSummary> {
  const groups = new Map<string, number[]>();

  for (const entry of entries) {
    const key = keyFn(entry);
    if (!groups.has(key)) {
      groups.set(key, []);
    }
    groups.get(key)!.push(entry.durationMs);
  }

  const result: Record<string, MetricSummary> = {};

  groups.forEach((durations, key) => {
    const sorted = [...durations].sort((a, b) => a - b);
    const count = sorted.length;
    const sum = sorted.reduce((acc, value) => acc + value, 0);
    const p95Index = Math.floor(0.95 * (count - 1));

    result[key] = {
      count,
      avgMs: Math.round(sum / count),
      minMs: Math.round(sorted[0]),
      maxMs: Math.round(sorted[count - 1]),
      p95Ms: Math.round(sorted[p95Index]),
    };
  });

  return result;
}

export function getApiMetricsSummary(): Record<string, MetricSummary> {
  return summarize(apiTimings, (entry) => `${entry.method} ${entry.endpoint}`);
}

export function getPageMetricsSummary(): Record<string, MetricSummary> {
  return summarize(pageLoads, (entry) => entry.page);
}

export interface PageBreakdown {
  count: number;
  avgTotalMs: number;
  avgApiWaitMs: number;
  avgReactMs: number;
}

/**
 * По каждой странице — средняя разбивка общего времени загрузки на
 * "ожидание API" и "остальное" (React-рендер, планирование запросов и
 * т.п.). Требование ТЗ "измерения должны позволять отличить задержку
 * React от задержки API".
 */
export function getPageBreakdownSummary(): Record<string, PageBreakdown> {
  const groups = new Map<string, PageLoadEntry[]>();

  for (const entry of pageLoads) {
    if (!groups.has(entry.page)) {
      groups.set(entry.page, []);
    }
    groups.get(entry.page)!.push(entry);
  }

  const result: Record<string, PageBreakdown> = {};

  groups.forEach((entries, page) => {
    const count = entries.length;
    const sum = (pick: (e: PageLoadEntry) => number) =>
      entries.reduce((acc, e) => acc + pick(e), 0);

    result[page] = {
      count,
      avgTotalMs: Math.round(sum((e) => e.durationMs) / count),
      avgApiWaitMs: Math.round(sum((e) => e.apiWaitMs) / count),
      avgReactMs: Math.round(sum((e) => e.reactMs) / count),
    };
  });

  return result;
}

export function getRawMetrics() {
  return { apiTimings: [...apiTimings], pageLoads: [...pageLoads], renders: [...renders] };
}

export interface RenderSummary {
  mountCount: number;
  updateCount: number;
  avgUpdateActualMs: number;
  maxUpdateActualMs: number;
}

/**
 * По каждой странице — сколько раз она монтировалась vs обновлялась
 * (update = re-render без размонтирования), и насколько дорогими были
 * эти update. Много update с ненулевым actualDurationMs на странице,
 * где данные не менялись — сигнал лишних re-render (ТЗ: "проверить
 * React render/re-render на тяжёлых страницах").
 */
export function getRenderSummary(): Record<string, RenderSummary> {
  const groups = new Map<string, RenderEntry[]>();

  for (const entry of renders) {
    if (!groups.has(entry.page)) {
      groups.set(entry.page, []);
    }
    groups.get(entry.page)!.push(entry);
  }

  const result: Record<string, RenderSummary> = {};

  groups.forEach((entries, page) => {
    const mounts = entries.filter((e) => e.phase === 'mount');
    const updates = entries.filter((e) => e.phase !== 'mount');
    const updateDurations = updates.map((e) => e.actualDurationMs);

    result[page] = {
      mountCount: mounts.length,
      updateCount: updates.length,
      avgUpdateActualMs:
        updateDurations.length > 0
          ? Math.round(
              (updateDurations.reduce((a, b) => a + b, 0) / updateDurations.length) * 10
            ) / 10
          : 0,
      maxUpdateActualMs:
        updateDurations.length > 0 ? Math.round(Math.max(...updateDurations) * 10) / 10 : 0,
    };
  });

  return result;
}

export function clearMetrics() {
  apiTimings.length = 0;
  pageLoads.length = 0;
  renders.length = 0;
}

export function printMetricsReport() {
  console.group('📊 Performance baseline — admin panel');
  console.log('Страницы (время до готовности основных данных):');
  console.table(getPageMetricsSummary());
  console.log('Страницы — разбивка на ожидание API vs остальное (React и т.п.):');
  console.table(getPageBreakdownSummary());
  console.log('Re-render по страницам (mount vs update):');
  console.table(getRenderSummary());
  console.log('API-запросы (длительность fetch по эндпоинту):');
  console.table(getApiMetricsSummary());
  console.groupEnd();
}

declare global {
  interface Window {
    __perfMetrics?: {
      getApiMetricsSummary: typeof getApiMetricsSummary;
      getPageMetricsSummary: typeof getPageMetricsSummary;
      getPageBreakdownSummary: typeof getPageBreakdownSummary;
      getRenderSummary: typeof getRenderSummary;
      getRawMetrics: typeof getRawMetrics;
      clearMetrics: typeof clearMetrics;
      printMetricsReport: typeof printMetricsReport;
    };
  }
}

if (typeof window !== 'undefined' && metricsEnabled) {
  window.__perfMetrics = {
    getApiMetricsSummary,
    getPageMetricsSummary,
    getPageBreakdownSummary,
    getRenderSummary,
    getRawMetrics,
    clearMetrics,
    printMetricsReport,
  };
}
