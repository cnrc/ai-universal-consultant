'use client';

import { useState, useEffect } from 'react';
import { extractApiErrorMessage } from '@/shared/lib/schemas';
import { X } from 'lucide-react';
import { useAgents, Agent } from '../hooks/use-agents';
import { useLLM } from '@/features/llm/hooks/use-llm';
import { usePrompts } from '@/features/prompts/hooks/use-prompts';
import { useToast } from '@/shared/hooks/use-toast';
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
  const { createAgent, updateAgent, isCreating, isUpdating } = useAgents();
  const { providers: llmProviders, isLoading: llmLoading } = useLLM();
  const { prompts, isLoading: promptsLoading } = usePrompts();
  const { success, error } = useToast();

  const [name, setName] = useState('');
  const [toneOfVoice, setToneOfVoice] = useState('');
  const [isActive, setIsActive] = useState(true);
  const [llmProviderId, setLlmProviderId] = useState('');
  const [promptTemplateId, setPromptTemplateId] = useState('');

  useEffect(() => {
    if (open && initialData && mode === 'edit') {
      setName(initialData.name);
      setToneOfVoice(initialData.tone_of_voice || '');
      setIsActive(initialData.is_active);
      setLlmProviderId(initialData.provider_config_id || '');
      setPromptTemplateId(initialData.prompt_template_id || '');
    }
    if (open && mode === 'create') {
      setName('');
      setToneOfVoice('');
      setIsActive(true);
      setLlmProviderId('');
      setPromptTemplateId('');
    }
  }, [open, initialData, mode]);

  if (!open) return null;

  const isLoading = llmLoading || promptsLoading;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    const data = {
      name: name.trim(),
      tone_of_voice: toneOfVoice.trim() || null,
      provider_config_id: llmProviderId || null,
      prompt_template_id: promptTemplateId || null,
      is_active: isActive,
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
  };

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

        <form onSubmit={handleSubmit} className="p-4 space-y-4">
          {/* Название агента */}
          <div className="space-y-2">
            <label htmlFor="agent-name" className="text-sm font-medium">
              Название агента
            </label>
            <input
              id="agent-name"
              type="text"
              placeholder="Например: Консультант по товарам"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
              autoFocus
            />
          </div>

          {/* Тон общения */}
          <div className="space-y-2">
            <label htmlFor="agent-tone" className="text-sm font-medium">
              Тон общения
            </label>
            <select
              id="agent-tone"
              value={toneOfVoice}
              onChange={(e) => setToneOfVoice(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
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
              value={llmProviderId}
              onChange={(e) => setLlmProviderId(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={isLoading}
            >
              <option value="">— Не выбран —</option>
              {llmProviders.map((provider: LLMProvider) => (
                <option key={provider.id} value={provider.id}>
                  {provider.provider_type} · {provider.model_name}
                </option>
              ))}
            </select>
            {!llmProviderId && (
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
              value={promptTemplateId}
              onChange={(e) => setPromptTemplateId(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={isLoading}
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
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="w-4 h-4 rounded border-primary text-primary focus:ring-primary"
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
              disabled={!name.trim() || isCreating || isUpdating || isLoading}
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