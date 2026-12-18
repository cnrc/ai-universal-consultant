'use client';

import { useQuery } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { knowledgeApi } from '../api/knowledge-api';
import { DataState } from '@/shared/components/ui';
import { queryKeys } from '@/shared/lib/query-keys';

interface Props {
  documentId: string | null;
  fileName: string;
  onClose: () => void;
}

/** Просмотр текста, извлечённого на стадии парсинга (предпросмотр, обрезается сервером). */
export function DocumentContentModal({ documentId, fileName, onClose }: Props) {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.knowledge.content(documentId),
    queryFn: ({ signal }) => knowledgeApi.getDocumentContent(documentId!, signal),
    enabled: !!documentId,
    // Содержимое меняется после Reparse — не держим его в кэше.
    staleTime: 0,
    gcTime: 0,
  });

  if (!documentId) return null;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div
        className="bg-background rounded-lg shadow-lg w-full max-w-3xl flex flex-col max-h-[85vh]"
        role="dialog"
        aria-modal="true"
        aria-label={`Извлечённое содержимое: ${fileName}`}
      >
        <div className="flex items-center justify-between p-4 border-b">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold">Извлечённое содержимое</h2>
            <p className="text-xs text-muted-foreground truncate">{fileName}</p>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded hover:bg-muted transition-colors"
            aria-label="Закрыть"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-4 overflow-auto">
          {isLoading || isError ? (
            <DataState
              isLoading={isLoading}
              isError={isError}
              onRetry={refetch}
              loadingLabel="Загружаем текст…"
              errorLabel="Не удалось загрузить извлечённое содержимое"
              minHeight="min-h-[160px]"
            />
          ) : data && data.text.length > 0 ? (
            <>
              <pre className="whitespace-pre-wrap wrap-break-word text-sm font-mono">{data.text}</pre>
              {data.truncated && (
                <p className="mt-3 text-xs text-muted-foreground">
                  Показаны первые {data.max_chars.toLocaleString('ru-RU')} символов. Полный текст
                  остаётся в хранилище и используется для индексации.
                </p>
              )}
            </>
          ) : (
            <p className="text-sm text-muted-foreground">Из файла не извлечено текста.</p>
          )}
        </div>
      </div>
    </div>
  );
}
