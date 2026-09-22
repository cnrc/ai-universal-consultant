import { useState, useMemo, memo } from 'react';
import { Download, Eye, Trash2, FileText, Search } from 'lucide-react';
import { Card, CardContent, Pagination } from '@/shared/components/ui';
import { Document } from '../hooks/use-knowledge';
import { DocumentStatusBadge } from './DocumentStatusBadge';

interface DocumentTableProps {
  documents: Document[];
  searchQuery?: string;
  isSearching?: boolean;
  pageSize?: number;
  onDelete?: (id: string) => void;
  onView?: (document: Document) => void;
  onDownload?: (document: Document) => void;
}

export const DocumentTable = memo(function DocumentTable({ 
  documents, 
  searchQuery = '',
  isSearching = false,
  pageSize = 10,
  onDelete, 
  onView,
  onDownload
}: DocumentTableProps) {
  const [currentPage, setCurrentPage] = useState(1);

  const totalPages = Math.ceil(documents.length / pageSize);
  const safeCurrentPage = Math.min(currentPage, Math.max(1, totalPages));

  const paginatedDocuments = useMemo(() => {
    const startIndex = (safeCurrentPage - 1) * pageSize;
    return documents.slice(startIndex, startIndex + pageSize);
  }, [documents, safeCurrentPage, pageSize]);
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
              {paginatedDocuments.map((doc) => (
                <tr key={doc.id} className="border-t hover:bg-muted/50 transition-colors">
                  <td className="py-3 px-4">
                    <div className="flex items-center gap-2">
                      <FileText className="w-4 h-4 text-muted-foreground" />
                      <span className="font-medium">
                        {highlightMatch(doc.file_name, searchQuery)}
                      </span>
                    </div>
                  </td>
                  <td className="py-3 px-4">
                    <DocumentStatusBadge status={doc.status} />
                  </td>
                  <td className="py-3 px-4 text-muted-foreground">
                    {formatFileSize(doc.file_size)}
                  </td>
                  <td className="py-3 px-4 text-muted-foreground">
                    {doc.organization_name}
                  </td>
                  <td className="py-3 px-4 text-muted-foreground">
                    {formatDate(doc.created_at)}
                  </td>
                  <td className="py-3 px-4 text-right">
                    <div className="flex justify-end gap-1">
                      {onView && (
                        <button
                          onClick={() => onView(doc)}
                          className="p-1 rounded hover:bg-muted transition-colors"
                          aria-label="Просмотр"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                      )}
                      {onDownload && doc.organization_id && (
                        <button
                          onClick={() => onDownload(doc)}
                          className="p-1 rounded hover:bg-muted transition-colors"
                          aria-label="Скачать"
                        >
                          <Download className="w-4 h-4" />
                        </button>
                      )}
                      {onDelete && (
                        <button
                          onClick={() => onDelete(doc.id)}
                          className="p-1 rounded hover:bg-muted transition-colors text-destructive"
                          aria-label="Удалить"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>

      <Pagination
        currentPage={safeCurrentPage}
        totalItems={documents.length}
        pageSize={pageSize}
        onPageChange={setCurrentPage}
        className="px-4 pb-2"
      />
    </Card>
  );
});