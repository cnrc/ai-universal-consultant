import { apiClient } from "@/api/client";

export type OperationKind = "document_indexing" | "price_import";
export type OperationStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled";

export interface OperationItem {
  id: string;
  kind: OperationKind;
  title: string;
  status: OperationStatus;
  stage?: string | null;
  progress_percent: number;
  /** «173 / 248 chunks» — только где число известно. */
  progress_current?: number | null;
  progress_total?: number | null;
  error_code?: string | null;
  /** Очищено сервером: без секретов. */
  error_message?: string | null;
  retryable: boolean;
  document_id?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at?: string | null;
}

export interface OperationsOverview {
  active: OperationItem[];
  recent: OperationItem[];
  /** Хэш видимого состояния — для обнаружения изменений. */
  revision: string;
}

export const tasksApi = {
  getOverview: (signal?: AbortSignal) =>
    apiClient<OperationsOverview>("/tasks/overview", { signal }),
};
