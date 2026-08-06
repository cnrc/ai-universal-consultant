import { getTenantId } from '@/shared/utils/tenant';

interface RequestOptions extends RequestInit {
  params?: Record<string, string | number | boolean>;
}

type ApiErrorPayload = {
  detail?: unknown;
  message?: unknown;
};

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

function getErrorMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== 'object') return fallback;

  const { detail, message } = payload as ApiErrorPayload;
  const validationMessage = formatValidationDetail(detail);

  if (validationMessage) return validationMessage;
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

export async function apiClient<T>(
  endpoint: string,
  options: RequestOptions = {}
): Promise<T> {
  const baseUrl = process.env.NEXT_PUBLIC_API_URL || '';
  const path = `${baseUrl}${endpoint}`;
  const url = new URL(path, typeof window !== 'undefined' ? window.location.origin : 'http://localhost');

  if (options.params) {
    Object.entries(options.params).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        url.searchParams.append(key, String(value));
      }
    });
  }

  const headers: Record<string, string> = {};
  const isFormData = options.body instanceof FormData;
  
  if (!isFormData) {
    headers['Content-Type'] = 'application/json';
  }

  Object.assign(headers, buildAuthHeaders());

  if (options.headers) {
    if (options.headers instanceof Headers) {
      options.headers.forEach((value, key) => {
        headers[key] = value;
      });
    } else if (Array.isArray(options.headers)) {
      options.headers.forEach(([key, value]) => {
        headers[key] = value;
      });
    } else {
      Object.entries(options.headers).forEach(([key, value]) => {
        if (value !== undefined && value !== null) {
          headers[key] = String(value);
        }
      });
    }
  }

  const response = await fetch(url.toString(), {
    ...options,
    headers,
    credentials: 'include',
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
