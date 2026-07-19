'use client';

import { useState } from 'react';
import { Plus, Search } from 'lucide-react';
import { useLLM, LLMProvider } from './hooks/use-llm';
import { ProviderTable } from './components/ProviderTable';

export function LLMPage() {
  const { providers, isLoading } = useLLM();
  const [searchQuery, setSearchQuery] = useState('');

  const filtered = providers.filter(
    (provider) =>
      provider.provider_type.toLowerCase().includes(searchQuery.toLowerCase()) ||
      provider.model_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      provider.organization_name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const handleEdit = (provider: LLMProvider) => {
    console.log('Edit provider:', provider);
  };

  const handleDelete = (id: string) => {
    console.log('Delete provider:', id);
  };

  const handleView = (provider: LLMProvider) => {
    console.log('View provider:', provider);
  };

  if (isLoading) {
    return <div className="text-center py-12">Загрузка...</div>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">LLM-провайдеры</h1>
          <p className="text-muted-foreground text-sm">
            Подключенные модели для генерации ответов
          </p>
        </div>
        <button className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90">
          <Plus className="w-4 h-4" />
          Подключить провайдера
        </button>
      </div>

      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
        <input
          type="text"
          placeholder="Поиск по провайдеру, модели или организации..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="w-full pl-9 pr-4 py-2 rounded-lg border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
        />
      </div>

      <ProviderTable
        providers={filtered}
        onEdit={handleEdit}
        onDelete={handleDelete}
        onView={handleView}
      />
    </div>
  );
}