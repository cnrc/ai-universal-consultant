'use client';

import { useState, useMemo, useCallback } from 'react';
import { Search, X } from 'lucide-react';
import { useKnowledge, Document } from './hooks/use-knowledge';
import { DocumentTable } from './components/DocumentTable';
import { UploadZone } from './components/UploadZone';
import { useToast } from '@/shared/hooks/use-toast';
import { DataState, TableSkeleton } from '@/shared/components/ui';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';

export function KnowledgePage() {
  const { success, error } = useToast();
  const { 
    documents, 
    isLoading, 
    isError,
    refetch,
    uploadDocument, 
    deleteDocument,
    downloadDocument,
    searchDocuments,
    isSearching,
    isUploading,
  } = useKnowledge();

  usePagePerformance('knowledge', isLoading);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<Document[] | null>(null);

  const filteredDocs = useMemo(() => {
    const query = searchQuery.toLowerCase().trim();
    if (!query) return documents;
    return documents.filter((doc) =>
      doc.file_name.toLowerCase().includes(query)
    );
  }, [documents, searchQuery]);

  const handleSearch = useCallback(async () => {
    if (!searchQuery.trim()) {
      setSearchResults(null);
      return;
    }

    try {
      const results = await searchDocuments.mutateAsync({
        query: searchQuery,
        top_k: 10,
      });

      const formattedResults: Document[] = results.map((r) => ({
        id: r.id,
        file_name: `Результат поиска #${r.chunk_index + 1}`,
        status: 'ready' as const,
        organization_id: '',
        organization_name: 'Организация',
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        file_size: undefined,
        source_url: undefined,
      }));
      setSearchResults(formattedResults);
    } catch {
      error('Ошибка при поиске');
      setSearchResults([]);
    }
  }, [searchQuery, searchDocuments, error]);

  const clearSearch = useCallback(() => {
    setSearchQuery('');
    setSearchResults(null);
  }, []);

  const handleUpload = useCallback(async (files: File[]) => {
    try {
      for (const file of files) {
        await uploadDocument.mutateAsync(file);
      }
      success(`Загружено ${files.length} файлов`);
    } catch {
      error('Ошибка при загрузке файлов');
    }
  }, [uploadDocument, success, error]);

  const handleDelete = useCallback(async (id: string) => {
    if (!confirm('Удалить документ?')) return;
    try {
      await deleteDocument.mutateAsync(id);
      success('Документ удален');
    } catch {
      error('Ошибка при удалении');
    }
  }, [deleteDocument, success, error]);

  const handleDownload = useCallback(async (doc: Document) => {
    try {
      const blob = await downloadDocument.mutateAsync(doc.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = doc.file_name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch {
      error('Ошибка при скачивании');
    }
  }, [downloadDocument, error]);

  const displayedDocs = useMemo(
    () => (searchResults !== null ? searchResults : filteredDocs),
    [searchResults, filteredDocs]
  );

  return (
    <PagePerfProfiler id="knowledge">
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">База знаний</h1>
        <p className="text-muted-foreground text-sm">
          Документы для RAG-поиска агентов
        </p>
      </div>

      <UploadZone onUpload={handleUpload} isUploading={isUploading} />

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1 max-w-2xl">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Поиск по названию или содержимому документов..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
            className="w-full pl-9 pr-10 py-2 rounded-lg border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
          />
          {searchQuery && (
            <button
              onClick={clearSearch}
              className="absolute right-3 top-1/2 -translate-y-1/2 p-0.5 rounded hover:bg-muted"
            >
              <X className="w-4 h-4 text-muted-foreground" />
            </button>
          )}
        </div>
        <button
          onClick={handleSearch}
          disabled={!searchQuery.trim() || isSearching}
          className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors whitespace-nowrap"
        >
          {isSearching ? 'Поиск...' : 'Найти'}
        </button>
      </div>

      {searchResults !== null && (
        <div className="flex items-center gap-2 text-sm">
          <span className="font-medium">
            Найдено: {searchResults.length} {searchResults.length === 1 ? 'документ' : 'документов'}
          </span>
          <button
            onClick={clearSearch}
            className="text-xs text-muted-foreground hover:text-foreground underline"
          >
            Очистить
          </button>
        </div>
      )}

      {isError && displayedDocs.length === 0 ? (
        <DataState
          isLoading={false}
          isError={isError}
          onRetry={refetch}
          errorLabel="Не удалось загрузить список документов"
        />
      ) : isLoading ? (
        <TableSkeleton columns={5} rows={5} />
      ) : (
        <DocumentTable
          documents={displayedDocs}
          searchQuery={searchQuery}
          isSearching={isSearching}
          onDelete={handleDelete}
          onDownload={handleDownload}
        />
      )}
    </div>
    </PagePerfProfiler>
  );
}