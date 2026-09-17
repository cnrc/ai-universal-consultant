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

export interface KnowledgeDocument {
  id: string;
  customer_id: string;
  file_name: string;
  file_path: string;
  source_url?: string;
  status: DocumentStatus;
  created_at: string;
  updated_at: string;
  is_processed: boolean;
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

  getDocuments: (signal?: AbortSignal) =>
    apiClient<KnowledgeDocument[]>("/knowledge/documents", { signal }),
  getDocument: (id: string, signal?: AbortSignal) =>
    apiClient<KnowledgeDocument>(`/knowledge/documents/${id}`, { signal }),
  deleteDocument: (id: string) =>
    apiClient<void>(`/knowledge/documents/${id}`, {
      method: "DELETE",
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
