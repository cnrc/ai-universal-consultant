import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

// recordApiTiming мокаем, чтобы проверять, что и с каким статусом
// записывается в метрики — без реального performance-metrics.ts
// (у него есть побочный эффект в виде window.__perfMetrics).
vi.mock('@/shared/lib/performance-metrics', () => ({
  recordApiTiming: vi.fn(),
}));

vi.mock('@/shared/utils/tenant', () => ({
  getTenantId: () => null,
}));

import { apiClient, ApiTimeoutError, ApiAbortError } from './client';
import { recordApiTiming } from '@/shared/lib/performance-metrics';

const mockedRecordApiTiming = vi.mocked(recordApiTiming);

/**
 * Мок fetch, который ведёт себя как настоящий: если ему передали signal,
 * подписывается на 'abort' и отклоняет промис с AbortError — ровно так
 * же, как это делает браузерный fetch при срабатывании AbortController.
 * Без этого тесты таймаута/отмены не имели бы смысла — apiClient просто
 * никогда не увидел бы AbortError.
 */
function makeHangingFetchMock() {
  return vi.fn((_url: string, init?: RequestInit) => {
    return new Promise((_resolve, reject) => {
      const signal = init?.signal;
      if (!signal) return;
      if (signal.aborted) {
        reject(new DOMException('Aborted', 'AbortError'));
        return;
      }
      signal.addEventListener('abort', () => {
        reject(new DOMException('Aborted', 'AbortError'));
      });
    });
  });
}

function makeOkResponse(body: unknown, status = 200) {
  return {
    ok: true,
    status,
    json: async () => body,
  } as Response;
}

beforeEach(() => {
  mockedRecordApiTiming.mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('apiClient — успешный запрос', () => {
  it('возвращает распарсенный JSON и пишет метрику с ok:true', async () => {
    const fetchMock = vi.fn().mockResolvedValue(makeOkResponse({ id: '1', name: 'Тест' }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await apiClient<{ id: string; name: string }>('/agents');

    expect(result).toEqual({ id: '1', name: 'Тест' });
    expect(mockedRecordApiTiming).toHaveBeenCalledTimes(1);
    expect(mockedRecordApiTiming).toHaveBeenCalledWith(
      expect.objectContaining({ endpoint: '/agents', method: 'GET', status: 200, ok: true })
    );
  });

  it('возвращает {} для ответа 204 без тела', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 204 } as Response);
    vi.stubGlobal('fetch', fetchMock);

    const result = await apiClient('/agents/123');

    expect(result).toEqual({});
  });
});

describe('apiClient — сетевая ошибка (не abort)', () => {
  it('пробрасывает ошибку как есть и пишет метрику network-error', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    await expect(apiClient('/agents')).rejects.toThrow('Failed to fetch');

    expect(mockedRecordApiTiming).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'network-error', ok: false })
    );
  });
});

describe('apiClient — timeout', () => {
  it('бросает ApiTimeoutError, если сервер не ответил за timeoutMs', async () => {
    vi.stubGlobal('fetch', makeHangingFetchMock());

    await expect(apiClient('/slow', { timeoutMs: 20 })).rejects.toBeInstanceOf(ApiTimeoutError);

    expect(mockedRecordApiTiming).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'timeout', ok: false })
    );
  });

  it('сообщение ApiTimeoutError упоминает секунды ожидания', async () => {
    vi.stubGlobal('fetch', makeHangingFetchMock());

    try {
      await apiClient('/slow', { timeoutMs: 20 });
      expect.unreachable('должен был бросить ApiTimeoutError');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiTimeoutError);
      expect((err as Error).message).toMatch(/\d+с/);
    }
  });
});

describe('apiClient — внешняя отмена (AbortController)', () => {
  it('бросает ApiAbortError, если вызывающая сторона отменила запрос', async () => {
    vi.stubGlobal('fetch', makeHangingFetchMock());
    const controller = new AbortController();

    const promise = apiClient('/agents', { signal: controller.signal, timeoutMs: 5000 });
    controller.abort();

    await expect(promise).rejects.toBeInstanceOf(ApiAbortError);

    expect(mockedRecordApiTiming).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'aborted', ok: false })
    );
  });

  it('немедленно отклоняет запрос, если signal уже был отменён до вызова', async () => {
    vi.stubGlobal('fetch', makeHangingFetchMock());
    const controller = new AbortController();
    controller.abort();

    await expect(
      apiClient('/agents', { signal: controller.signal, timeoutMs: 5000 })
    ).rejects.toBeInstanceOf(ApiAbortError);
  });
});

describe('apiClient — различение timeout и внешней отмены', () => {
  // Важная оговорка: JS однопоточный, и микрозадачи полностью отрабатывают
  // до следующего макрозадания — буквально одновременное срабатывание
  // двух независимых abort() в детерминированном unit-тесте воспроизвести
  // нельзя (это не многопоточная гонка в классическом смысле). Ниже —
  // не воспроизведение самой гонки, а проверка того, что причина отмены
  // не путается в двух однозначных сценариях очерёдности. Гарантия того,
  // что реализация вообще устойчива к такой гонке, даётся не тестом, а
  // самим способом реализации: причина (`abortCause`) фиксируется прямо
  // в обработчике, который вызывает abort(), а не вычисляется постфактум
  // чтением состояния внешнего signal — это гарантия "первый пишет —
  // выигрывает", а не поведение, которое можно детерминированно проверить
  // через подбор таймингов.
  it('внешняя отмена, случившаяся раньше таймаута, — это ApiAbortError', async () => {
    vi.stubGlobal('fetch', makeHangingFetchMock());
    const controller = new AbortController();

    const promise = apiClient('/agents', { signal: controller.signal, timeoutMs: 5000 });
    controller.abort();

    await expect(promise).rejects.toBeInstanceOf(ApiAbortError);
  });

  it('таймаут, сработавший раньше внешней отмены, — это ApiTimeoutError', async () => {
    vi.stubGlobal('fetch', makeHangingFetchMock());
    const controller = new AbortController();

    const promise = apiClient('/agents', { signal: controller.signal, timeoutMs: 10 });
    // Внешняя отмена приходит заведомо позже, чем успевает сработать
    // таймаут (10мс) — к этому моменту запрос уже должен быть завершён
    // как timeout, а обработчик внешнего сигнала уже отписан.
    setTimeout(() => controller.abort(), 100);

    await expect(promise).rejects.toBeInstanceOf(ApiTimeoutError);
  });
});

describe('apiClient — очистка ресурсов после завершения', () => {
  it('снимает обработчик внешнего abort-сигнала после успешного ответа', async () => {
    const fetchMock = vi.fn().mockResolvedValue(makeOkResponse({}));
    vi.stubGlobal('fetch', fetchMock);

    const controller = new AbortController();
    const removeSpy = vi.spyOn(controller.signal, 'removeEventListener');

    await apiClient('/agents', { signal: controller.signal });

    expect(removeSpy).toHaveBeenCalledWith('abort', expect.any(Function));
  });

  it('очищает внутренний timeout после успешного ответа (поздний timeout не должен ничего отменить)', async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = vi.fn().mockResolvedValue(makeOkResponse({}));
      vi.stubGlobal('fetch', fetchMock);

      const clearTimeoutSpy = vi.spyOn(globalThis, 'clearTimeout');

      await apiClient('/agents', { timeoutMs: 50 });

      expect(clearTimeoutSpy).toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});
