'use client';

import { useState } from 'react';
import { Search, X } from 'lucide-react';
import { useKnowledge, Document } from './hooks/use-knowledge';
import { DocumentTable } from './components/DocumentTable';
import { UploadZone } from './components/UploadZone';

export function KnowledgePage() {
  const { documents, isLoading } = useKnowledge();
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<Document[] | null>(null);
  const [isSearching, setIsSearching] = useState(false);

  // Фильтрация документов по названию
  const filteredDocs = documents.filter(
    (doc) =>
      doc.file_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      doc.organization_name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  // Поиск по содержимому (имитация)
  const handleSearch = () => {
    if (!searchQuery.trim()) {
      setSearchResults(null);
      setIsSearching(false);
      return;
    }

    setIsSearching(true);
    
    // Имитация поиска по содержимому
    // В реальном приложении здесь был бы запрос к API
    setTimeout(() => {
      const results = documents.filter((doc) => {
        // Ищем в названии
        if (doc.file_name.toLowerCase().includes(searchQuery.toLowerCase())) {
          return true;
        }
        // Имитация поиска в содержимом (для демо)
        // В реальности здесь был бы поиск по chunks
        return doc.file_name.toLowerCase().includes('catalog') || 
               doc.file_name.toLowerCase().includes('faq');
      });
      setSearchResults(results.length > 0 ? results : []);
      setIsSearching(false);
    }, 500);
  };

  const clearSearch = () => {
    setSearchQuery('');
    setSearchResults(null);
    setIsSearching(false);
  };

  const displayedDocs = searchResults !== null ? searchResults : filteredDocs;

  if (isLoading) {
    return <div className="text-center py-12">Загрузка...</div>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">База знаний</h1>
        <p className="text-muted-foreground text-sm">
          Документы для RAG-поиска агентов
        </p>
      </div>

      {/* Upload Zone */}
      <UploadZone />

      {/* Поиск */}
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

      {/* Результаты поиска */}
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

      {/* Таблица документов */}
      <DocumentTable
        documents={displayedDocs}
        searchQuery={searchQuery}
        isSearching={isSearching}
      />
    </div>
  );
}