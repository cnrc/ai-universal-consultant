'use client';

import { useMemo, useState } from 'react';
import dynamic from 'next/dynamic';
import { Plus, Search } from 'lucide-react';
import { useLLM, LLMProvider } from './hooks/use-llm';
import { ProviderTable } from './components/ProviderTable';

const LLMFormModal = dynamic(
  () => import('./components/LLMFormModal').then((mod) => mod.LLMFormModal),
  { ssr: false }
);

export function LLMPage() {
  const { providers, isLoading, deleteProvider } = useLLM();
  const [searchQuery, setSearchQuery] = useState('');
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [editingProvider, setEditingProvider] = useState<LLMProvider | null>(null);

  const filtered = useMemo(() => {
    const query = searchQuery.toLowerCase();
    return providers.filter(
      (provider) =>
        provider.provider_type.toLowerCase().includes(query) ||
        provider.model_name.toLowerCase().includes(query)
    );
  }, [providers, searchQuery]);

  const handleEdit = (provider: LLMProvider) => {
    setEditingProvider(provider);
  };

  const handleDelete = async (id: string) => {
    if (!confirm('Удалить провайдера?')) return;
    try {
      await deleteProvider.mutateAsync(id);
    } catch {
      // error handled by mutation
    }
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
        <button
          onClick={() => setIsCreateOpen(true)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
        >
          <Plus className="w-4 h-4" />
          Подключить провайдера
        </button>
      </div>

      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
        <input
          type="text"
          placeholder="Поиск по провайдеру или модели..."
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

      {isCreateOpen && (
        <LLMFormModal
          open
          onOpenChange={setIsCreateOpen}
          mode="create"
        />
      )}

      {editingProvider && (
        <LLMFormModal
          open={!!editingProvider}
          onOpenChange={() => setEditingProvider(null)}
          mode="edit"
          initialData={editingProvider}
        />
      )}
    </div>
  );
}