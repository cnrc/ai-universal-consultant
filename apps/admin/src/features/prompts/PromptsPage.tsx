'use client';

import { useMemo, useState } from 'react';
import dynamic from 'next/dynamic';
import { Plus, Search } from 'lucide-react';
import { usePrompts, Prompt } from './hooks/use-prompts';
import { PromptCard } from './components/PromptCard';
import { useToast } from '@/shared/hooks/use-toast';

const PromptFormModal = dynamic(
  () => import('./components/PromptFormModal').then((mod) => mod.PromptFormModal),
  { ssr: false }
);

export function PromptsPage() {
  const { success, error } = useToast();
  const { prompts, isLoading, deletePrompt } = usePrompts();
  const [searchQuery, setSearchQuery] = useState('');
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [editingPrompt, setEditingPrompt] = useState<Prompt | null>(null);

  const filtered = useMemo(() => {
    const query = searchQuery.toLowerCase();
    return prompts.filter(
      (prompt) =>
        prompt.name.toLowerCase().includes(query) ||
        prompt.template_text.toLowerCase().includes(query)
    );
  }, [prompts, searchQuery]);

  const handleEdit = (prompt: Prompt) => {
    setEditingPrompt(prompt);
  };

  const handleDelete = async (id: string) => {
    if (!confirm('Удалить промпт?')) return;
    try {
      await deletePrompt.mutateAsync(id);
      success('Промпт удален');
    } catch {
      error('Ошибка при удалении промпта');
    }
  };

  if (isLoading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="h-40 animate-pulse bg-muted rounded-lg" />
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Промпты</h1>
          <p className="text-muted-foreground text-sm">
            Системные промпты для агентов
          </p>
        </div>
        <button
          onClick={() => setIsCreateOpen(true)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
        >
          <Plus className="w-4 h-4" />
          Создать промпт
        </button>
      </div>

      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
        <input
          type="text"
          placeholder="Поиск по названию или тексту..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="w-full pl-9 pr-4 py-2 rounded-lg border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
        />
      </div>

      {filtered.length === 0 ? (
        <div className="text-center py-12 border rounded-lg">
          <p className="text-muted-foreground">Промпты не найдены</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {filtered.map((prompt) => (
            <PromptCard
              key={prompt.id}
              prompt={prompt}
              onEdit={handleEdit}
              onDelete={handleDelete}
            />
          ))}
        </div>
      )}

      {isCreateOpen && (
        <PromptFormModal
          open
          onOpenChange={setIsCreateOpen}
          mode="create"
        />
      )}

      {editingPrompt && (
        <PromptFormModal
          open={!!editingPrompt}
          onOpenChange={() => setEditingPrompt(null)}
          mode="edit"
          initialData={editingPrompt}
        />
      )}
    </div>
  );
}