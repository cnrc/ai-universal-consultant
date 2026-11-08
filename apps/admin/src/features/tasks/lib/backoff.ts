import type { OperationItem, OperationsOverview } from "../api/tasks-api";

export const POLL_BASE_MS = 2_000;
export const POLL_MAX_MS = 15_000;
/** Сколько опросов подряд без изменений до удвоения интервала. */
export const POLL_STEP = 3;

/** 2с, 2с, 2с, 4с, 4с, 4с, 8с, … до 15с, пока ничего не меняется. */
export function backoffInterval(unchangedPolls: number): number {
  const doublings = Math.floor(Math.max(0, unchangedPolls) / POLL_STEP);
  return Math.min(POLL_MAX_MS, POLL_BASE_MS * 2 ** doublings);
}

/**
 * Задержка до следующего опроса или false, если опрос не нужен.
 * Опрашиваем только пока есть активные операции — это и есть отсутствие
 * «агрессивного постоянного polling».
 */
export function nextPollDelay(
  hasActive: boolean,
  unchangedPolls: number,
): number | false {
  return hasActive ? backoffInterval(unchangedPolls) : false;
}

export interface Transitions {
  completed: OperationItem[];
  failed: OperationItem[];
  /** Были активны, а теперь нет (завершились, упали, удалены). */
  settledIds: string[];
  /** Появились активные операции, которых раньше не было. */
  newIds: string[];
}

/** Сравнить предыдущий и новый снимок. prev === null — первая загрузка. */
export function detectTransitions(
  prev: OperationsOverview | null,
  next: OperationsOverview,
): Transitions {
  const out: Transitions = { completed: [], failed: [], settledIds: [], newIds: [] };
  if (!prev) return out;

  const prevActive = new Set(prev.active.map((o) => o.id));
  const nextActive = new Set(next.active.map((o) => o.id));
  const recentById = new Map(next.recent.map((o) => [o.id, o]));

  for (const id of prevActive) {
    if (nextActive.has(id)) continue;
    out.settledIds.push(id);
    const done = recentById.get(id);
    if (done?.status === "completed") out.completed.push(done);
    else if (done?.status === "failed") out.failed.push(done);
  }
  for (const id of nextActive) {
    if (!prevActive.has(id)) out.newIds.push(id);
  }
  return out;
}
