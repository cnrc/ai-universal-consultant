import { apiClient } from '@/api/client';

export interface Product {
  id: string;
  customer_id: string;
  sku: string;
  name: string;
  description?: string;
  category?: string;
  unit?: string;
  created_at: string;
  updated_at: string;
}

export interface Service {
  id: string;
  customer_id: string;
  name: string;
  description?: string;
  category?: string;
  duration_minutes?: number;
  created_at: string;
  updated_at: string;
}

export interface PriceItem {
  id: string;
  customer_id: string;
  product_id?: string;
  service_id?: string;
  price: number;
  currency: string;
  created_at: string;
  updated_at: string;
}

export interface ProductCreate {
  sku: string;
  name: string;
  description?: string;
  category?: string;
  unit?: string;
}

export type ProductUpdate = Partial<ProductCreate>;

export interface ServiceCreate {
  name: string;
  description?: string;
  category?: string;
  duration_minutes?: number;
}

export type ServiceUpdate = Partial<ServiceCreate>;

export interface PriceItemCreate {
  product_id?: string;
  service_id?: string;
  price: number;
  currency?: string;
}

export type PriceItemUpdate = Partial<PriceItemCreate>;

export type PriceImportErrorCode =
  | 'unsupported_format'
  | 'file_too_large'
  | 'invalid_file'
  | 'empty_file'
  | 'too_many_rows'
  | 'missing_column'
  | 'duplicate_column'
  | 'missing_field'
  | 'unknown_row_type'
  | 'invalid_price'
  | 'invalid_value'
  | 'value_too_long'
  | 'duplicate_key';

/** Ошибка импорта: строка и колонка Excel (строка 1 — заголовок). */
export type PriceImportRowError = {
  row: number;
  column: string | null;
  code: PriceImportErrorCode;
  message: string;
};

export type PriceImportState = 'previewed' | 'confirmed' | 'completed' | 'failed';

/** Результат загрузки .xlsx: данные прайса на этом этапе ещё НЕ изменены. */
export type PriceImportPreview = {
  import_id: string;
  file_name: string;
  state: PriceImportState;
  total_rows: number;
  new_rows: number;
  update_rows: number;
  error_rows: number;
  errors: PriceImportRowError[];
  errors_truncated: boolean;
  ignored_columns: string[];
  can_confirm: boolean;
  expires_at: string;
  task_id: string | null;
};

export type PriceImportConfirmResponse = {
  import_id: string;
  task_id: string;
  status: 'pending' | 'processing' | 'completed' | 'failed';
  state: PriceImportState;
};

export type PriceImportStatus = {
  task_id: string;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'cancelled';
  progress?: number;
  stage?: string | null;
  result?: Record<string, unknown> | null;
  error?: string | null;
  error_code?: string | null;
};

export type ProductListParams = {
  skip?: number;
  limit?: number;
  category?: string;
  search?: string;
};

export type ServiceListParams = {
  skip?: number;
  limit?: number;
  category?: string;
  search?: string;
};

export type PriceListParams = {
  skip?: number;
  limit?: number;
};

export type PriceSearchResult = {
  type: 'product' | 'service';
  id: string;
  name: string;
  price: number | null;
  currency: string | null;
  description?: string;
  category?: string;
  sku?: string;
  unit?: string;
  duration_minutes?: number;
};

export const pricingApi = {
  getProducts: (params?: ProductListParams, signal?: AbortSignal) => {
    const searchParams = new URLSearchParams();
    if (params?.skip) searchParams.append('skip', String(params.skip));
    if (params?.limit) searchParams.append('limit', String(params.limit));
    if (params?.category) searchParams.append('category', params.category);
    if (params?.search) searchParams.append('search', params.search);
    const query = searchParams.toString();
    return apiClient<Product[]>(`/products${query ? `?${query}` : ''}`, { signal });
  },

  getProduct: (id: string, signal?: AbortSignal) => apiClient<Product>(`/products/${id}`, { signal }),

  createProduct: (data: ProductCreate) =>
    apiClient<Product>('/products', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  updateProduct: (id: string, data: ProductUpdate) =>
    apiClient<Product>(`/products/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  deleteProduct: (id: string) =>
    apiClient<void>(`/products/${id}`, {
      method: 'DELETE',
    }),

  getServices: (params?: ServiceListParams, signal?: AbortSignal) => {
    const searchParams = new URLSearchParams();
    if (params?.skip) searchParams.append('skip', String(params.skip));
    if (params?.limit) searchParams.append('limit', String(params.limit));
    if (params?.category) searchParams.append('category', params.category);
    if (params?.search) searchParams.append('search', params.search);
    const query = searchParams.toString();
    return apiClient<Service[]>(`/services${query ? `?${query}` : ''}`, { signal });
  },

  getService: (id: string, signal?: AbortSignal) => apiClient<Service>(`/services/${id}`, { signal }),

  createService: (data: ServiceCreate) =>
    apiClient<Service>('/services', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  updateService: (id: string, data: ServiceUpdate) =>
    apiClient<Service>(`/services/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  deleteService: (id: string) =>
    apiClient<void>(`/services/${id}`, {
      method: 'DELETE',
    }),

  getPrices: (params?: PriceListParams, signal?: AbortSignal) => {
    const searchParams = new URLSearchParams();
    if (params?.skip) searchParams.append('skip', String(params.skip));
    if (params?.limit) searchParams.append('limit', String(params.limit));
    const query = searchParams.toString();
    return apiClient<PriceItem[]>(`/prices${query ? `?${query}` : ''}`, { signal });
  },

  getPrice: (id: string, signal?: AbortSignal) => apiClient<PriceItem>(`/prices/${id}`, { signal }),

  createPrice: (data: PriceItemCreate) =>
    apiClient<PriceItem>('/prices', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  updatePrice: (id: string, data: PriceItemUpdate) =>
    apiClient<PriceItem>(`/prices/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  deletePrice: (id: string) =>
    apiClient<void>(`/prices/${id}`, {
      method: 'DELETE',
    }),

  /** Загрузка локального .xlsx (multipart) -> preview. Прайс не меняется. */
  uploadPriceImport: (file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return apiClient<PriceImportPreview>('/prices/imports', {
      method: 'POST',
      body: formData,
      // Парсинг и валидация большого файла выполняются в запросе.
      timeoutMs: 120_000,
    });
  },

  getPriceImport: (importId: string) =>
    apiClient<PriceImportPreview>(`/prices/imports/${importId}`),

  /** Подтверждение: ставит запись в очередь `imports`. */
  confirmPriceImport: (importId: string) =>
    apiClient<PriceImportConfirmResponse>(`/prices/imports/${importId}/confirm`, {
      method: 'POST',
    }),

  getImportStatus: (taskId: string) =>
    apiClient<PriceImportStatus>(`/prices/import/${taskId}`),

  lookupPricelist: () => 
    apiClient<Record<string, unknown>>('/prices/lookup/pricelist'),
  
  lookupProduct: (sku: string) =>
    apiClient<Record<string, unknown>>(`/prices/lookup/product/${sku}`),
  
  lookupService: (name: string) =>
    apiClient<Record<string, unknown>>(`/prices/lookup/service/${name}`),
  
  searchPrice: (query: string) =>
    apiClient<PriceSearchResult>(`/prices/lookup/search?query=${encodeURIComponent(query)}`),
};