'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { usePrompts } from '../hooks/use-prompts';
import { useToast } from '@/shared/hooks/use-toast';
import { promptFormSchema, extractApiErrorMessage, type PromptFormValues } from '@/shared/lib/schemas';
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

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<PromptFormValues>({
    resolver: zodResolver(promptFormSchema),
    defaultValues: { name: '', template_text: '' },
  });

  useEffect(() => {
    if (open && initialData && mode === 'edit') {
      reset({ name: initialData.name, template_text: initialData.template_text });
    }
    if (open && mode === 'create') {
      reset({ name: '', template_text: '' });
    }
  }, [open, initialData, mode, reset]);

  if (!open) return null;

  const onSubmit = handleSubmit(async (values) => {
    const data = {
      name: values.name.trim(),
      template_text: values.template_text.trim(),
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
    } catch (err) {
      error(extractApiErrorMessage(err, `Ошибка при ${mode === 'create' ? 'создании' : 'обновлении'} промпта`));
    }
  });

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

        <form onSubmit={onSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="prompt-name" className="text-sm font-medium">
              Название промпта
            </label>
            <input
              id="prompt-name"
              type="text"
              placeholder="Например: Розница — базовый"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              autoFocus
              {...register('name')}
            />
            {errors.name && <p className="text-xs text-destructive">{errors.name.message}</p>}
          </div>

          <div className="space-y-2">
            <label htmlFor="prompt-template" className="text-sm font-medium">
              Текст промпта
            </label>
            <textarea
              id="prompt-template"
              placeholder="Введите системный промпт..."
              className="w-full min-h-50 rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('template_text')}
            />
            {errors.template_text && (
              <p className="text-xs text-destructive">{errors.template_text.message}</p>
            )}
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
              disabled={isCreating || isUpdating}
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