import { Download, Eye, Trash2, FileText, Search, RotateCw, RefreshCw, Layers } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import type { OperationItem } from '@/features/tasks/api/tasks-api';
import { Document } from '../hooks/use-knowledge';
import type { DocumentAction } from '../api/knowledge-api';
import { ACTION_LABELS, STAGE_LABELS, resolveRowState } from '../lib/pipeline';
import { PipelineStatus } from './PipelineStatus';

const ACTION_ICONS = {
  retry: RotateCw,
  reparse: RefreshCw,
  revectorize: Layers,
} as const;

interface DocumentTableProps {
  documents: Document[];
  searchQuery?: string;
  isSearching?: boolean;
  /** Живые операции по id документа (из единого опроса). */
  documentOps?: Map<string, OperationItem>;
  /** Есть ли право на изменение (иначе кнопки изменяющих действий скрыты). */
  canWrite?: boolean;
  isActionPending?: (id: string, action?: DocumentAction) => boolean;
  onAction?: (action: 'retry' | 'reparse' | 'revectorize', doc: Document) => void;
  onDelete?: (id: string) => void;
  onViewContent?: (document: Document) => void;
  onDownload?: (document: Document) => void;
}

export function DocumentTable({ 
  documents, 
  searchQuery = '',
  isSearching = false,
  documentOps,
  canWrite = true,
  isActionPending,
  onAction,
  onDelete,
  onViewContent,
  onDownload,
}: DocumentTableProps) {
  if (isSearching) {
    return (
      <Card>
        <CardContent className="p-8 text-center">
          <div className="animate-pulse flex flex-col items-center gap-3">
            <Search className="w-8 h-8 text-muted-foreground animate-bounce" />
            <p className="text-muted-foreground">Поиск по документам...</p>
          </div>
        </CardContent>
      </Card>
    );
  }

  if (documents.length === 0) {
    return (
      <Card>
        <CardContent className="p-8 text-center">
          <p className="text-muted-foreground">
            {searchQuery ? 'Ничего не найдено' : 'Документы не найдены'}
          </p>
          {searchQuery && (
            <p className="text-xs text-muted-foreground mt-1">
              Попробуйте изменить поисковый запрос
            </p>
          )}
        </CardContent>
      </Card>
    );
  }

  const formatDate = (date: string) => {
    return new Date(date).toLocaleDateString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  };

  const formatFileSize = (bytes?: number) => {
    if (!bytes) return '—';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
  };

  const highlightMatch = (text: string, query: string) => {
    if (!query) return text;
    const index = text.toLowerCase().indexOf(query.toLowerCase());
    if (index === -1) return text;
    return (
      <>
        {text.slice(0, index)}
        <mark className="bg-yellow-200/60 px-0.5 rounded">
          {text.slice(index, index + query.length)}
        </mark>
        {text.slice(index + query.length)}
      </>
    );
  };

  return (
    <Card>
      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/50">
              <tr>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Файл
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Статус
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Размер
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Загружен
                </th>
                <th className="text-right py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Действия
                </th>
              </tr>
            </thead>
            <tbody>
              {documents.map((doc) => {
                const state = resolveRowState(doc, documentOps?.get(doc.id));
                const can = (a: DocumentAction) => state.actions.includes(a);
                const busy = isActionPending?.(doc.id) ?? false;
                const iconBtn =
                  'p-1 rounded hover:bg-muted transition-colors disabled:opacity-40 disabled:cursor-not-allowed';
                const showError = state.stage === 'failed' && state.errorMessage;

                return (
                  <tr key={doc.id} className="border-t hover:bg-muted/50 transition-colors align-top">
                    <td className="py-3 px-4">
                      <div className="flex items-center gap-2">
                        <FileText className="w-4 h-4 text-muted-foreground shrink-0" />
                        <span className="font-medium">
                          {highlightMatch(doc.file_name, searchQuery)}
                        </span>
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <PipelineStatus state={state} />
                      {showError && (
                        <div
                          role="alert"
                          className="mt-2 rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-xs text-red-800 max-w-sm"
                        >
                          <p className="font-medium">
                            Этап «{STAGE_LABELS[state.failedStage ?? 'failed']}»
                          </p>
                          <p className="mt-0.5">{state.errorMessage}</p>
                          {canWrite && can('retry') && onAction && (
                            <button
                              onClick={() => onAction('retry', doc)}
                              disabled={busy}
                              className="mt-1.5 inline-flex items-center gap-1 rounded border border-red-300 bg-white px-2 py-0.5 font-medium hover:bg-red-100 disabled:opacity-50"
                            >
                              <RotateCw className="w-3 h-3" />
                              {ACTION_LABELS.retry}
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-muted-foreground">
                      {formatFileSize(doc.file_size)}
                    </td>
                    <td className="py-3 px-4 text-muted-foreground">
                      {formatDate(doc.created_at)}
                    </td>
                    <td className="py-3 px-4 text-right">
                      <div className="flex justify-end gap-1">
                        {onViewContent && can('view_content') && (
                          <button
                            onClick={() => onViewContent(doc)}
                            className={iconBtn}
                            aria-label={ACTION_LABELS.view_content}
                            title={ACTION_LABELS.view_content}
                          >
                            <Eye className="w-4 h-4" />
                          </button>
                        )}
                        {onDownload && doc.organization_id && (
                          <button
                            onClick={() => onDownload(doc)}
                            className={iconBtn}
                            aria-label="Скачать"
                            title="Скачать"
                          >
                            <Download className="w-4 h-4" />
                          </button>
                        )}
                        {canWrite &&
                          onAction &&
                          (['retry', 'reparse', 'revectorize'] as const)
                            // Retry уже есть в блоке ошибки.
                            .filter((a) => can(a) && !(a === 'retry' && showError))
                            .map((a) => {
                              const Icon = ACTION_ICONS[a];
                              return (
                                <button
                                  key={a}
                                  onClick={() => onAction(a, doc)}
                                  disabled={busy}
                                  className={iconBtn}
                                  aria-label={ACTION_LABELS[a]}
                                  title={ACTION_LABELS[a]}
                                >
                                  <Icon className="w-4 h-4" />
                                </button>
                              );
                            })}
                        {canWrite && onDelete && can('delete') && (
                          <button
                            onClick={() => onDelete(doc.id)}
                            disabled={busy}
                            className={`${iconBtn} text-destructive`}
                            aria-label={ACTION_LABELS.delete}
                            title={ACTION_LABELS.delete}
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}