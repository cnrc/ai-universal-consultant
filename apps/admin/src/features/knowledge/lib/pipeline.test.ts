import { describe, it, expect } from 'vitest';
import { formatChunkProgress, resolveRowState } from './pipeline';
import type { KnowledgeDocument } from '../api/knowledge-api';
import type { OperationItem } from '@/features/tasks/api/tasks-api';

const doc = (over: Partial<KnowledgeDocument> = {}): KnowledgeDocument => ({
  id: 'd1',
  customer_id: 'c1',
  file_name: 'a.pdf',
  file_path: 'x',
  status: 'uploaded',
  stage: 'uploaded',
  progress: 0,
  progress_percent: 0,
  chunk_count: 0,
  embedded_chunk_count: 0,
  available_actions: ['delete'],
  created_at: '2026-10-23T10:00:00Z',
  updated_at: '2026-10-23T10:00:00Z',
  is_processed: false,
  ...over,
});

const op = (over: Partial<OperationItem> = {}): OperationItem => ({
  id: 'doc:d1',
  kind: 'document_indexing',
  title: 'a.pdf',
  status: 'processing',
  stage: 'embedding',
  progress_percent: 67,
  progress_current: 173,
  progress_total: 248,
  retryable: false,
  document_id: 'd1',
  updated_at: '2026-10-23T10:05:00Z',
  ...over,
});

describe('formatChunkProgress', () => {
  it('формат «173 / 248 chunks»', () => {
    expect(formatChunkProgress(173, 248)).toBe('173 / 248 chunks');
  });
  it('нет total — нет строки', () => {
    expect(formatChunkProgress(0, 0)).toBeNull();
    expect(formatChunkProgress(5, null)).toBeNull();
  });
  it('current ограничивается total', () => {
    expect(formatChunkProgress(300, 248)).toBe('248 / 248 chunks');
  });
});

describe('resolveRowState', () => {
  it('без операции — состояние из документа', () => {
    const s = resolveRowState(doc({ stage: 'ready', available_actions: ['reparse', 'delete'] }));
    expect(s.stage).toBe('ready');
    expect(s.isActive).toBe(false);
    expect(s.actions).toEqual(['reparse', 'delete']);
  });

  it('свежая операция перекрывает устаревший список', () => {
    const s = resolveRowState(doc(), op());
    expect(s.stage).toBe('embedding');
    expect(s.current).toBe(173);
    expect(s.total).toBe(248);
    expect(s.isActive).toBe(true);
    // действия документа посчитаны для другого этапа — только удаление
    expect(s.actions).toEqual(['delete']);
  });

  it('старая операция не перекрывает более свежий документ', () => {
    const s = resolveRowState(
      doc({ stage: 'ready', updated_at: '2026-10-23T11:00:00Z', available_actions: ['reparse', 'delete'] }),
      op(),
    );
    expect(s.stage).toBe('ready');
    expect(s.actions).toContain('reparse');
  });

  it('упавшая операция показывает этап ошибки и текст', () => {
    const s = resolveRowState(
      doc(),
      op({ status: 'failed', stage: 'embedding', error_message: 'Сервис недоступен' }),
    );
    expect(s.stage).toBe('failed');
    expect(s.failedStage).toBe('embedding');
    expect(s.errorMessage).toBe('Сервис недоступен');
    expect(s.isActive).toBe(false);
  });

  it('при совпадении этапов действия берутся с сервера', () => {
    const s = resolveRowState(
      doc({ stage: 'embedding', available_actions: ['delete', 'view_content'] }),
      op(),
    );
    expect(s.actions).toEqual(['delete', 'view_content']);
  });
});

describe('resolveRowState: готовый документ', () => {
  it('показывает total / total, даже если счётчик прогона равен 0', () => {
    const s = resolveRowState(
      doc({ stage: 'ready', chunk_count: 248, embedded_chunk_count: 0, available_actions: ['delete'] }),
    );
    expect(s.current).toBe(248);
    expect(s.total).toBe(248);
  });
});
