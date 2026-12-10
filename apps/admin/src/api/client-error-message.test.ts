import { describe, it, expect, vi, afterEach } from 'vitest';

vi.mock('@/shared/lib/performance-metrics', () => ({ recordApiTiming: vi.fn() }));
vi.mock('@/shared/utils/tenant', () => ({ getTenantId: () => null }));

import { apiClient } from './client';

function mockErrorResponse(status: number, body: unknown) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })),
  );
}

describe('apiClient: структурированный detail', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('показывает message из объекта detail', async () => {
    mockErrorResponse(415, { detail: { code: 'unsupported_format', message: 'Допустим только формат .xlsx.' } });
    await expect(apiClient('/prices/imports')).rejects.toThrow('Допустим только формат .xlsx.');
  });

  it('добавляет строку и колонку из errors[]', async () => {
    mockErrorResponse(422, {
      detail: {
        code: 'missing_column',
        message: 'Заголовок файла не соответствует шаблону.',
        errors: [{ row: 1, column: 'price', code: 'missing_column', message: 'Нет колонки «price».' }],
      },
    });
    await expect(apiClient('/prices/imports')).rejects.toThrow(
      'Заголовок файла не соответствует шаблону. строка 1, колонка price: Нет колонки «price».',
    );
  });

  it('ограничивает число вклеиваемых ошибок', async () => {
    const errors = Array.from({ length: 9 }, (_, i) => ({ row: i + 2, column: 'sku', message: 'x' }));
    mockErrorResponse(422, { detail: { message: 'Ошибки.', errors } });
    const error = await apiClient('/x').catch((e: Error) => e);
    expect((error as Error).message.match(/строка/g)).toHaveLength(5);
  });

  it('строковый detail и fallback работают как раньше', async () => {
    mockErrorResponse(404, { detail: 'Импорт не найден.' });
    await expect(apiClient('/x')).rejects.toThrow('Импорт не найден.');
    mockErrorResponse(500, { detail: { foo: 1 } });
    await expect(apiClient('/x')).rejects.toThrow('API Error: 500');
  });
});
