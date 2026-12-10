import { getTenantId } from '@/shared/utils/tenant';
import { recordApiTiming } from '@/shared/lib/performance-metrics';

/** Централизованный дефолтный timeout для всех запросов через apiClient. */
const DEFAULT_TIMEOUT_MS = 20_000;

interface RequestOptions extends RequestInit {
  params?: Record<string, string | number | boolean>;
  /** Переопределить дефолтный timeout для конкретного запроса (мс). */
  timeoutMs?: number;
}

type ApiErrorPayload = {
  detail?: unknown;
  message?: unknown;
};

/**
 * Запрос не уложился в timeout. Отличается от обычной сетевой ошибки —
 * позволяет UI показать "Не дождались ответа, попробуйте ещё раз" вместо
 * общего "Что-то пошло не так".
 */
export class ApiTimeoutError extends Error {
  readonly endpoint: string;
  readonly timeoutMs: number;

  constructor(endpoint: string, timeoutMs: number) {
    super(`Превышено время ожидания ответа (${Math.round(timeoutMs / 1000)}с). Попробуйте ещё раз.`);
    this.name = 'ApiTimeoutError';
    this.endpoint = endpoint;
    this.timeoutMs = timeoutMs;
  }
}

/**
 * Запрос был отменён вызывающей стороной (например, пользователь ушёл
 * со страницы или изменил фильтры до завершения предыдущего запроса).
 * Это не ошибка приложения — компоненты обычно должны её тихо
 * игнорировать (не показывать toast с ошибкой).
 */
export class ApiAbortError extends Error {
  constructor() {
    super('Запрос отменён.');
    this.name = 'ApiAbortError';
  }
}

function formatValidationDetail(detail: unknown): string | undefined {
  if (!Array.isArray(detail)) return undefined;

  const messages = detail.flatMap((issue) => {
    if (!issue || typeof issue !== 'object') return [];

    const { loc, msg } = issue as { loc?: unknown; msg?: unknown };
    if (typeof msg !== 'string') return [];

    const location = Array.isArray(loc)
      ? loc
          .filter((part, index) => !(index === 0 && part === 'body'))
          .map(String)
          .join('.')
      : '';

    return [location ? `${location}: ${msg}` : msg];
  });

  return messages.length > 0 ? messages.join('; ') : undefined;
}

/** Сколько построчных ошибок вклеивать в сообщение об ошибке. */
const MAX_INLINE_ROW_ERRORS = 5;

/**
 * Структурированный detail вида `{ code, message, errors?: [{row, column, message}] }`
 * (например, отказ импорта прайса): человекочитаемое сообщение + первые ошибки
 * с указанием строки и колонки.
 */
function formatObjectDetail(detail: unknown): string | undefined {
  if (!detail || typeof detail !== 'object' || Array.isArray(detail)) return undefined;

  const { message, errors } = detail as { message?: unknown; errors?: unknown };
  if (typeof message !== 'string') return undefined;
  if (!Array.isArray(errors) || errors.length === 0) return message;

  const rows = errors.slice(0, MAX_INLINE_ROW_ERRORS).flatMap((e: unknown) => {
    if (!e || typeof e !== 'object') return [];
    const { row, column, message: text } = e as {
      row?: unknown;
      column?: unknown;
      message?: unknown;
    };
    if (typeof text !== 'string') return [];
    const where = [
      typeof row === 'number' ? `строка ${row}` : '',
      typeof column === 'string' && column ? `колонка ${column}` : '',
    ]
      .filter(Boolean)
      .join(', ');
    return [where ? `${where}: ${text}` : text];
  });

  return rows.length > 0 ? `${message} ${rows.join('; ')}` : message;
}

function getErrorMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== 'object') return fallback;

  const { detail, message } = payload as ApiErrorPayload;
  const validationMessage = formatValidationDetail(detail);

  if (validationMessage) return validationMessage;
  const objectMessage = formatObjectDetail(detail);
  if (objectMessage) return objectMessage;
  if (typeof detail === 'string') return detail;
  if (typeof message === 'string') return message;
  return fallback;
}

export function buildAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  const token =
    typeof window !== 'undefined' ? localStorage.getItem('access_token') : null;
  const tenantId = getTenantId();

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  if (tenantId) {
    headers['X-Tenant-ID'] = tenantId;
  }

  return headers;
}

function now(): number {
  return typeof performance !== 'undefined' ? performance.now() : Date.now();
}

export async function apiClient<T>(
  endpoint: string,
  options: RequestOptions = {}
): Promise<T> {
  const { params, timeoutMs = DEFAULT_TIMEOUT_MS, signal: externalSignal, ...fetchOptions } = options;

  const baseUrl = process.env.NEXT_PUBLIC_API_URL || '';
  const path = `${baseUrl}${endpoint}`;
  const url = new URL(path, typeof window !== 'undefined' ? window.location.origin : 'http://localhost');

  if (params) {
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        url.searchParams.append(key, String(value));
      }
    });
  }

  const headers: Record<string, string> = {};
  const isFormData = fetchOptions.body instanceof FormData;

  if (!isFormData) {
    headers['Content-Type'] = 'application/json';
  }

  Object.assign(headers, buildAuthHeaders());

  if (fetchOptions.headers) {
    if (fetchOptions.headers instanceof Headers) {
      fetchOptions.headers.forEach((value, key) => {
        headers[key] = value;
      });
    } else if (Array.isArray(fetchOptions.headers)) {
      fetchOptions.headers.forEach(([key, value]) => {
        headers[key] = value;
      });
    } else {
      Object.entries(fetchOptions.headers).forEach(([key, value]) => {
        if (value !== undefined && value !== null) {
          headers[key] = String(value);
        }
      });
    }
  }

  // Централизованный timeout + поддержка внешней отмены (AbortController),
  // переданной вызывающим кодом через options.signal. Оба источника
  // "гасят" один и тот же внутренний контроллер, чтобы fetch реально
  // прерывался в обоих случаях, а не просто переставал ждаться в JS.
  //
  // Причину отмены фиксируем ЯВНО, в момент самого вызова abort() —
  // а не постфактум чтением externalSignal.aborted в catch-блоке.
  // Иначе возможна гонка: если timeout и внешняя отмена срабатывают
  // почти одновременно, externalSignal может успеть стать aborted=true
  // к моменту проверки, даже если реальной причиной ИМЕННО ЭТОЙ отмены
  // был таймаут — и тогда таймаут ошибочно запишется как внешняя отмена.
  let abortCause: 'timeout' | 'external' | null = null;

  const timeoutController = new AbortController();
  const timeoutId = setTimeout(() => {
    if (abortCause === null) abortCause = 'timeout';
    timeoutController.abort();
  }, timeoutMs);

  const onExternalAbort = () => {
    if (abortCause === null) abortCause = 'external';
    timeoutController.abort();
  };
  if (externalSignal) {
    if (externalSignal.aborted) {
      abortCause = 'external';
      timeoutController.abort();
    } else {
      externalSignal.addEventListener('abort', onExternalAbort);
    }
  }

  const method = (fetchOptions.method || 'GET').toUpperCase();
  const startedAt = now();

  let response: Response;
  try {
    response = await fetch(url.toString(), {
      ...fetchOptions,
      headers,
      credentials: 'include',
      signal: timeoutController.signal,
    });
  } catch (err) {
    const durationMs = now() - startedAt;
    clearTimeout(timeoutId);
    if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort);

    if (err instanceof Error && err.name === 'AbortError') {
      // На случай если fetch сам по себе бросил AbortError раньше, чем
      // сработал любой из двух обработчиков выше (защитный дефолт —
      // не должно происходить при нормальном потоке, но безопаснее
      // считать неопознанную отмену таймаутом, а не внешней отменой,
      // чтобы пользователь не терял сообщение об ошибке молча).
      const cause = abortCause ?? 'timeout';

      recordApiTiming({
        endpoint,
        method,
        durationMs,
        status: cause === 'external' ? 'aborted' : 'timeout',
        ok: false,
        timestamp: Date.now(),
      });
      throw cause === 'external' ? new ApiAbortError() : new ApiTimeoutError(endpoint, timeoutMs);
    }

    recordApiTiming({
      endpoint,
      method,
      durationMs,
      status: 'network-error',
      ok: false,
      timestamp: Date.now(),
    });
    throw err;
  }

  clearTimeout(timeoutId);
  if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort);

  const durationMs = now() - startedAt;
  recordApiTiming({
    endpoint,
    method,
    durationMs,
    status: response.status,
    ok: response.ok,
    timestamp: Date.now(),
  });

  if (response.status === 401) {
    if (typeof window !== 'undefined') {
      localStorage.removeItem('access_token');
      localStorage.removeItem('user_data');
      localStorage.removeItem('currentOrgId');
      window.location.href = '/login';
    }
    throw new Error('Session expired. Please login again.');
  }

  if (!response.ok) {
    let errorMessage = `API Error: ${response.status}`;
    try {
      const errorData: unknown = await response.json();
      errorMessage = getErrorMessage(errorData, errorMessage);
    } catch {
    }
    throw new Error(errorMessage);
  }

  if (response.status === 204) {
    return {} as T;
  }

  return response.json();
}
