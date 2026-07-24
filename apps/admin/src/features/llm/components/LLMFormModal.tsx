'use client';

import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { useLLM } from '../hooks/use-llm';
import { useToast } from '@/shared/hooks/use-toast';
import type { LLMProvider } from '../hooks/use-llm';
import type { UpdateLLMProviderDto } from '../api/llm-api';

interface LLMFormModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: 'create' | 'edit';
  initialData?: LLMProvider;
}

export function LLMFormModal({
  open,
  onOpenChange,
  mode,
  initialData,
}: LLMFormModalProps) {
  const { createProvider, updateProvider, isCreating, isUpdating, providers } = useLLM();
  const { success, error } = useToast();

  const [providerType, setProviderType] = useState('');
  const [modelName, setModelName] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [settingsJson, setSettingsJson] = useState('{\n  "temperature": 0.5\n}');

  useEffect(() => {
    if (open && initialData && mode === 'edit') {
      setProviderType(initialData.provider_type);
      setModelName(initialData.model_name);
      setApiKey('');
      setSettingsJson(JSON.stringify(initialData.settings, null, 2));
    }
    if (open && mode === 'create') {
      setProviderType('');
      setModelName('');
      setApiKey('');
      setSettingsJson('{\n  "temperature": 0.5\n}');
    }
  }, [open, initialData, mode]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    let settings: { temperature: number; max_tokens?: number; top_p?: number };
    try {
      settings = JSON.parse(settingsJson);
    } catch {
      error('Некорректный JSON в настройках');
      return;
    }

    try {
      if (mode === 'create') {
        if (!apiKey.trim()) {
          error('API-ключ обязателен');
          return;
        }
        await createProvider.mutateAsync({
          provider_type: providerType,
          model_name: modelName.trim(),
          api_key: apiKey.trim(),
          settings,
        });
        success('Провайдер подключен');
      } else if (initialData) {
        const updateData: UpdateLLMProviderDto = {
          model_name: modelName.trim(),
          settings,
        };
        if (apiKey.trim()) {
          updateData.api_key = apiKey.trim();
        }
        await updateProvider.mutateAsync({
          id: initialData.id,
          data: updateData,
        });
        success('Провайдер обновлен');
      }
      onOpenChange(false);
    } catch {
      error(`Ошибка при ${mode === 'create' ? 'подключении' : 'обновлении'} провайдера`);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">
            {mode === 'create' ? 'Подключить LLM-провайдера' : 'Редактировать провайдера'}
          </h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 space-y-4" autoComplete="off">
          {/* Тип провайдера — выбираем из списка уже подключенных в БД */}
          <div className="space-y-2">
            <label htmlFor="provider-type" className="text-sm font-medium">
              Тип провайдера
            </label>
            <select
              id="provider-type"
              value={providerType}
              onChange={(e) => setProviderType(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
              disabled={mode === 'edit'}
            >
              <option value="">— Выберите —</option>
              {providers.map((p) => (
                <option key={p.id} value={p.provider_type}>
                  {p.provider_type} · {p.model_name}
                </option>
              ))}
            </select>
          </div>

          {/* Название модели */}
          <div className="space-y-2">
            <label htmlFor="model-name" className="text-sm font-medium">
              Название модели
            </label>
            <input
              id="model-name"
              type="text"
              placeholder="Например: gpt-4.1"
              value={modelName}
              onChange={(e) => setModelName(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
            />
          </div>

          {/* API-ключ */}
          <div className="space-y-2">
            <label htmlFor="api-key" className="text-sm font-medium">
              {mode === 'edit' ? 'API-ключ (оставьте пустым, чтобы не менять)' : 'API-ключ'}
            </label>
            <input
              id="api-key"
              type="text"
              placeholder={mode === 'edit' ? 'Введите новый ключ для замены' : 'sk-••••••••••••••••'}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required={mode === 'create'}
            />
            {mode === 'edit' && (
              <p className="text-xs text-muted-foreground">
                Ключ шифруется при сохранении. Если не менять — останется старый.
              </p>
            )}
          </div>

          {/* Настройки JSON */}
          <div className="space-y-2">
            <label htmlFor="settings-json" className="text-sm font-medium">
              Настройки (JSON)
            </label>
            <textarea
              id="settings-json"
              value={settingsJson}
              onChange={(e) => setSettingsJson(e.target.value)}
              className="w-full min-h-25 px-3 py-2 border rounded-lg text-sm font-mono bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
            />
            <p className="text-xs text-muted-foreground">Пример: {"{ \"temperature\": 0.5, \"max_tokens\": 1000 }"}</p>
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
                ? 'Подключить'
                : 'Сохранить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}