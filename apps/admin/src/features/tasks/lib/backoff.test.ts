import { describe, it, expect } from 'vitest';
import {
  backoffInterval,
  detectTransitions,
  nextPollDelay,
  POLL_BASE_MS,
  POLL_MAX_MS,
} from './backoff';
import type { OperationItem, OperationsOverview } from '../api/tasks-api';

const op = (id: string, status: OperationItem['status']): OperationItem => ({
  id,
  kind: 'document_indexing',
  title: id,
  status,
  progress_percent: 0,
  retryable: false,
});

const snap = (active: OperationItem[], recent: OperationItem[] = []): OperationsOverview => ({
  active,
  recent,
  revision: 'r',
});

describe('backoffInterval', () => {
  it('растёт ступенями и упирается в максимум', () => {
    expect(backoffInterval(0)).toBe(POLL_BASE_MS);
    expect(backoffInterval(2)).toBe(POLL_BASE_MS);
    expect(backoffInterval(3)).toBe(POLL_BASE_MS * 2);
    expect(backoffInterval(6)).toBe(POLL_BASE_MS * 4);
    expect(backoffInterval(9)).toBe(POLL_MAX_MS); // 16с > потолка 15с
    expect(backoffInterval(1000)).toBe(POLL_MAX_MS);
  });

  it('отрицательные значения трактуются как 0', () => {
    expect(backoffInterval(-5)).toBe(POLL_BASE_MS);
  });
});

describe('nextPollDelay', () => {
  it('без активных операций опрос останавливается', () => {
    expect(nextPollDelay(false, 0)).toBe(false);
  });
  it('с активными — по backoff', () => {
    expect(nextPollDelay(true, 3)).toBe(POLL_BASE_MS * 2);
  });
});

describe('detectTransitions', () => {
  it('первая загрузка не считается переходом (нет «ложных» тостов)', () => {
    const t = detectTransitions(null, snap([op('a', 'processing')]));
    expect(t).toEqual({ completed: [], failed: [], settledIds: [], newIds: [] });
  });

  it('находит завершённую и упавшую операции', () => {
    const prev = snap([op('a', 'processing'), op('b', 'processing'), op('c', 'processing')]);
    const next = snap([op('c', 'processing')], [op('a', 'completed'), op('b', 'failed')]);
    const t = detectTransitions(prev, next);
    expect(t.completed.map((o) => o.id)).toEqual(['a']);
    expect(t.failed.map((o) => o.id)).toEqual(['b']);
    expect(t.settledIds.sort()).toEqual(['a', 'b']);
  });

  it('удалённая операция — settled, но без тоста', () => {
    const t = detectTransitions(snap([op('a', 'processing')]), snap([]));
    expect(t.settledIds).toEqual(['a']);
    expect(t.completed).toEqual([]);
    expect(t.failed).toEqual([]);
  });

  it('новые активные операции попадают в newIds', () => {
    const t = detectTransitions(snap([]), snap([op('n', 'pending')]));
    expect(t.newIds).toEqual(['n']);
  });
});
