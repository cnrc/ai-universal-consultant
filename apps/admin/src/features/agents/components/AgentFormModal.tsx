'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useAgentsList, Agent } from '../hooks/use-agents';
import { useLLM } from '@/features/llm/hooks/use-llm';
import { usePrompts } from '@/features/prompts/hooks/use-prompts';
import { useToast } from '@/shared/hooks/use-toast';
import { agentFormSchema, extractApiErrorMessage, type AgentFormValues } from '@/shared/lib/schemas';
import type { LLMProvider } from '@/features/llm/api/llm-api';
import type { PromptTemplate } from '@/features/prompts/api/prompts-api';

interface AgentFormModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: 'create' | 'edit';
  initialData?: Agent;
}

export function AgentFormModal({
  open,
  onOpenChange,
  mode,
  initialData,
}: AgentFormModalProps) {
  const { createAgent, updateAgent, isCreating, isUpdating } = useAgentsList();
  const { providers: llmProviders, isLoading: llmLoading } = useLLM();
  const { prompts, isLoading: promptsLoading } = usePrompts();
  const { success, error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    watch,
    formState: { errors },
  } = useForm<AgentFormValues>({
    resolver: zodResolver(agentFormSchema),
    defaultValues: {
      name: '',
      tone_of_voice: '',
      provider_config_id: '',
      prompt_template_id: '',
      is_active: true,
    },
  });

  const selectedProviderId = watch('provider_config_id');

  useEffect(() => {
    if (open && initialData && mode === 'edit') {
      reset({
        name: initialData.name,
        tone_of_voice: initialData.tone_of_voice || '',
        provider_config_id: initialData.provider_config_id || '',
        prompt_template_id: initialData.prompt_template_id || '',
        is_active: initialData.is_active,
      });
    }
    if (open && mode === 'create') {
      reset({
        name: '',
        tone_of_voice: '',
        provider_config_id: '',
        prompt_template_id: '',
        is_active: true,
      });
    }
  }, [open, initialData, mode, reset]);

  if (!open) return null;

  const isLoading = llmLoading || promptsLoading;

  const onSubmit = handleSubmit(async (values) => {
    const data = {
      name: values.name.trim(),
      tone_of_voice: values.tone_of_voice?.trim() || null,
      provider_config_id: values.provider_config_id || null,
      prompt_template_id: values.prompt_template_id || null,
      is_active: values.is_active,
    };

    try {
      if (mode === 'create') {
        await createAgent.mutateAsync(data);
        success('Агент создан');
      } else if (initialData) {
        await updateAgent.mutateAsync({
          id: initialData.id,
          data,
        });
        success('Агент обновлен');
      }
      onOpenChange(false);
    } catch (err) {
      error(extractApiErrorMessage(err, 'Ошибка при сохранении'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">
            {mode === 'create' ? 'Создать агента' : 'Редактировать агента'}
          </h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-4 space-y-4">
          {/* Название агента */}
          <div className="space-y-2">
            <label htmlFor="agent-name" className="text-sm font-medium">
              Название агента
            </label>
            <input
              id="agent-name"
              type="text"
              placeholder="Например: Консультант по товарам"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              autoFocus
              {...register('name')}
            />
            {errors.name && <p className="text-xs text-destructive">{errors.name.message}</p>}
          </div>

          {/* Тон общения */}
          <div className="space-y-2">
            <label htmlFor="agent-tone" className="text-sm font-medium">
              Тон общения
            </label>
            <select
              id="agent-tone"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('tone_of_voice')}
            >
              <option value="">— Не выбран —</option>
              <option value="Дружелюбный">Дружелюбный</option>
              <option value="Формальный">Формальный</option>
              <option value="Нейтральный">Нейтральный</option>
              <option value="Профессиональный">Профессиональный</option>
            </select>
          </div>

          {/* LLM-провайдер */}
          <div className="space-y-2">
            <label htmlFor="agent-llm" className="text-sm font-medium">
              LLM-провайдер
            </label>
            <select
              id="agent-llm"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={isLoading}
              {...register('provider_config_id')}
            >
              <option value="">— Не выбран —</option>
              {llmProviders.map((provider: LLMProvider) => (
                <option key={provider.id} value={provider.id}>
                  {provider.provider_type} · {provider.model_name}
                </option>
              ))}
            </select>
            {!selectedProviderId && (
              <p className="text-xs text-destructive">Без провайдера агент не сможет отвечать</p>
            )}
          </div>

          {/* Prompt template */}
          <div className="space-y-2">
            <label htmlFor="agent-prompt" className="text-sm font-medium">
              Prompt template
            </label>
            <select
              id="agent-prompt"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={isLoading}
              {...register('prompt_template_id')}
            >
              <option value="">— Не выбран —</option>
              {prompts.map((prompt: PromptTemplate) => (
                <option key={prompt.id} value={prompt.id}>
                  {prompt.name}
                </option>
              ))}
            </select>
          </div>

          {/* Активен */}
          <div className="flex items-center gap-3 py-2">
            <label htmlFor="agent-active" className="text-sm font-medium cursor-pointer">
              Агент активен
            </label>
            <input
              id="agent-active"
              type="checkbox"
              className="w-4 h-4 rounded border-primary text-primary focus:ring-primary"
              {...register('is_active')}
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
              disabled={isCreating || isUpdating || isLoading}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isCreating || isUpdating
                ? 'Сохранение...'
                : mode === 'create'
                ? 'Создать агента'
                : 'Сохранить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}