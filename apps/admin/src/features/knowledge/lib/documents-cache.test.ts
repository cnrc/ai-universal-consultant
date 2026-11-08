import { describe, it, expect } from 'vitest';
import { mergeUpdatedDocument } from './documents-cache';
import type { KnowledgeDocument } from '../api/knowledge-api';

type Row = KnowledgeDocument & { organization_id: string; organization_name: string };

const row = (over: Partial<Row> = {}): Row => ({
  id: 'd1',
  customer_id: 'c1',
  file_name: 'a.pdf',
  file_path: 'x',
  status: 'failed',
  stage: 'failed',
  progress: 50,
  progress_percent: 50,
  chunk_count: 10,
  embedded_chunk_count: 3,
  available_actions: ['retry', 'delete'],
  created_at: '2026-11-01T10:00:00Z',
  updated_at: '2026-11-01T10:00:00Z',
  is_processed: false,
  organization_id: 'c1',
  organization_name: 'Организация',
  ...over,
});

// Ответ API содержит только серверные поля (без organization_id и т.п.).
const serverDoc = (over: Partial<KnowledgeDocument> = {}): KnowledgeDocument => ({
  id: 'd1',
  customer_id: 'c1',
  file_name: 'a.pdf',
  file_path: 'x',
  status: 'chunked',
  stage: 'embedding',
  progress: 50,
  progress_percent: 50,
  chunk_count: 10,
  embedded_chunk_count: 0,
  available_actions: ['delete'],
  created_at: '2026-11-01T10:00:00Z',
  updated_at: '2026-11-01T11:00:00Z',
  is_processed: false,
  ...over,
});

describe('mergeUpdatedDocument', () => {
  it('обновляет поля сервера и сохраняет клиентские', () => {
    const list = [row(), row({ id: 'd2' })];
    const out = mergeUpdatedDocument(list, serverDoc())!;
    expect(out[0].stage).toBe('embedding');
    expect(out[0].available_actions).toEqual(['delete']);
    // без слияния кнопка «Скачать» (зависит от organization_id) пропадала
    expect(out[0].organization_id).toBe('c1');
    expect(out[0].organization_name).toBe('Организация');
  });

  it('не трогает другие документы', () => {
    const list = [row(), row({ id: 'd2' })];
    const out = mergeUpdatedDocument(list, serverDoc())!;
    expect(out[1]).toBe(list[1]);
  });

  it('пустой кэш остаётся пустым', () => {
    expect(mergeUpdatedDocument(undefined, row())).toBeUndefined();
  });
});
