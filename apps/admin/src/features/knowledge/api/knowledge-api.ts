import { apiClient, buildAuthHeaders } from "@/api/client";

export type DocumentStatus =
  | "uploaded"
  | "parsing"
  | "parsed"
  | "chunking"
  | "chunked"
  | "embedding"
  | "embedded"
  | "indexing"
  | "ready"
  | "failed";

/** Этап для UI. Вычисляется на сервере из статуса документа. */
export type DocumentStage =
  | "uploaded"
  | "parsing"
  | "chunking"
  | "embedding"
  | "indexing"
  | "ready"
  | "failed";

/** Действия, которые сервер допускает для документа прямо сейчас. */
export type DocumentAction =
  | "retry"
  | "reparse"
  | "revectorize"
  | "delete"
  | "view_content";

export interface KnowledgeDocument {
  id: string;
  customer_id: string;
  file_name: string;
  file_path: string;
  source_url?: string;
  status: DocumentStatus;
  stage: DocumentStage;
  /** Этап, на котором упала обработка (только для failed); его повторяет Retry. */
  failed_stage?: DocumentStage | null;
  progress: number;
  progress_percent: number;
  chunk_count: number;
  embedded_chunk_count: number;
  error_code?: string | null;
  /** Уже очищено сервером: без секретов и сырых текстов исключений. */
  error_message?: string | null;
  available_actions: DocumentAction[];
  created_at: string;
  updated_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  parsed_at?: string | null;
  is_processed: boolean;
}

export interface DocumentContent {
  text: string;
  truncated: boolean;
  max_chars: number;
}

export interface SearchRequest {
  query: string;
  top_k?: number;
}

export interface SearchResult {
  id: string;
  document_id: string;
  chunk_index: number;
  content: string;
}

export const knowledgeApi = {
  uploadDocument: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient<KnowledgeDocument>("/knowledge/documents", {
      method: "POST",
      body: formData,
      // Сама индексация (извлечение текста, эмбеддинги) идёт асинхронно
      // в Celery — этот запрос только принимает файл (до 10МБ) и
      // сохраняет его. Но на медленном соединении даже сама передача
      // файла может не уложиться в общий дефолт 20с, поэтому даём
      // отдельный, более щедрый timeout именно для загрузки.
      timeoutMs: 60_000,
    });
  },

  getDocuments: (
    params?: { skip?: number; limit?: number },
    signal?: AbortSignal,
  ) => {
    const searchParams = new URLSearchParams();
    if (params?.skip !== undefined) searchParams.append("skip", String(params.skip));
    if (params?.limit !== undefined) searchParams.append("limit", String(params.limit));
    const query = searchParams.toString();
    return apiClient<KnowledgeDocument[]>(
      `/knowledge/documents${query ? `?${query}` : ""}`,
      { signal },
    );
  },
  getDocument: (id: string, signal?: AbortSignal) =>
    apiClient<KnowledgeDocument>(`/knowledge/documents/${id}`, { signal }),
  deleteDocument: (id: string) =>
    apiClient<void>(`/knowledge/documents/${id}`, {
      method: "DELETE",
    }),

  retryDocument: (id: string) =>
    apiClient<KnowledgeDocument>(`/knowledge/documents/${id}/retry`, {
      method: "POST",
    }),
  reparseDocument: (id: string) =>
    apiClient<KnowledgeDocument>(`/knowledge/documents/${id}/reparse`, {
      method: "POST",
    }),
  revectorizeDocument: (id: string) =>
    apiClient<KnowledgeDocument>(`/knowledge/documents/${id}/revectorize`, {
      method: "POST",
    }),
  getDocumentContent: (id: string, signal?: AbortSignal) =>
    apiClient<DocumentContent>(`/knowledge/documents/${id}/content`, {
      signal,
    }),

  downloadDocument: async (id: string) => {
    const baseUrl = process.env.NEXT_PUBLIC_API_URL || "";
    const path = `${baseUrl}/knowledge/documents/${id}/download`;
    const url = new URL(
      path,
      typeof window !== "undefined"
        ? window.location.origin
        : "http://localhost",
    );

    const response = await fetch(url.toString(), {
      headers: buildAuthHeaders(),
      credentials: "include",
    });

    if (!response.ok) {
      throw new Error(`Ошибка при скачивании файла (${response.status})`);
    }

    return response.blob();
  },

  // Поиск
  search: (data: SearchRequest) =>
    apiClient<SearchResult[]>("/knowledge/search", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
