const BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export async function apiClient<T>(
  endpoint: string, 
  options: RequestInit = {}
): Promise<T> {
  const tenantId = typeof window !== 'undefined' ? localStorage.getItem('tenant_id') : null;

  const response = await fetch(`${BASE_URL}${endpoint}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(tenantId && { 'X-Tenant-ID': tenantId }),
      ...options.headers,
    },
  });

  if (!response.ok) {
    const body = await response.text().catch(() => "");
    let detail: string | undefined;

    try {
      detail = body ? (JSON.parse(body) as { detail?: string }).detail : undefined;
    } catch {
      // ignore non-JSON bodies
    }

    throw new Error(detail || body || `HTTP error! status: ${response.status}`);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json();
}