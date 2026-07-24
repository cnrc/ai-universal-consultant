'use client';

import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { usePrompts } from '../hooks/use-prompts';
import { useToast } from '@/shared/hooks/use-toast';
import type { Prompt } from '../hooks/use-prompts';

interface PromptFormModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: 'create' | 'edit';
  initialData?: Prompt;
}

export function PromptFormModal({
  open,
  onOpenChange,
  mode,
  initialData,
}: PromptFormModalProps) {
  const { createPrompt, updatePrompt, isCreating, isUpdating } = usePrompts();
  const { success, error } = useToast();

  const [name, setName] = useState('');
  const [templateText, setTemplateText] = useState('');

  useEffect(() => {
    if (open && initialData && mode === 'edit') {
      setName(initialData.name);
      setTemplateText(initialData.template_text);
    }
    if (open && mode === 'create') {
      setName('');
      setTemplateText('');
    }
  }, [open, initialData, mode]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    const data = {
      name: name.trim(),
      template_text: templateText.trim(),
    };

    try {
      if (mode === 'create') {
        await createPrompt.mutateAsync(data);
        success('Промпт создан');
      } else if (initialData) {
        await updatePrompt.mutateAsync({
          id: initialData.id,
          data,
        });
        success('Промпт обновлен');
      }
      onOpenChange(false);
    } catch {
      error(`Ошибка при ${mode === 'create' ? 'создании' : 'обновлении'} промпта`);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-2xl">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">
            {mode === 'create' ? 'Создать промпт' : 'Редактировать промпт'}
          </h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="prompt-name" className="text-sm font-medium">
              Название промпта
            </label>
            <input
              id="prompt-name"
              type="text"
              placeholder="Например: Розница — базовый"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
              autoFocus
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="prompt-template" className="text-sm font-medium">
              Текст промпта
            </label>
            <textarea
              id="prompt-template"
              placeholder="Введите системный промпт..."
              value={templateText}
              onChange={(e) => setTemplateText(e.target.value)}
              className="w-full min-h-50 rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              required
            />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={!name.trim() || !templateText.trim() || isCreating || isUpdating}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isCreating || isUpdating
                ? 'Сохранение...'
                : mode === 'create'
                ? 'Создать промпт'
                : 'Сохранить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}