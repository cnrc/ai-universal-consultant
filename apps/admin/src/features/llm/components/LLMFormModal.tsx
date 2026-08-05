'use client';

import { useEffect, useMemo } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useLLM, useSupportedProviderTypes } from '../hooks/use-llm';
import { useToast } from '@/shared/hooks/use-toast';
import type { LLMProvider } from '../hooks/use-llm';
import {
  createLlmProviderCreateSchema,
  llmProviderUpdateSchema,
  extractApiErrorMessage,
} from '@/shared/lib/schemas';
import { Input, Label, Select } from '@/shared/components/ui';

type LLMProviderFormValues = {
  provider_type?: string;
  model_name: string;
  api_key_plaintext?: string;
  temperature: number;
  max_tokens?: number;
  top_p?: number;
};

interface LLMFormModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: 'create' | 'edit';
  initialData?: LLMProvider;
}

export function LLMFormModal({ open, onOpenChange, mode, initialData }: LLMFormModalProps) {
  const { createProvider, updateProvider, isCreating, isUpdating } = useLLM();
  const { providerTypes, isLoading: isLoadingTypes } = useSupportedProviderTypes();
  const { success, error } = useToast();

  const isEdit = mode === 'edit';

  const createSchema = useMemo(
    () => createLlmProviderCreateSchema(providerTypes.map((p) => p.value)),
    [providerTypes]
  );

  const form = useForm<LLMProviderFormValues>({
    resolver: zodResolver(
      isEdit 
        ? llmProviderUpdateSchema 
        : createSchema
    ),
    defaultValues: isEdit 
      ? { 
          model_name: '', 
          api_key_plaintext: '',
          temperature: 0.5,
          max_tokens: undefined,
          top_p: undefined,
        }
      : { 
          provider_type: '', 
          model_name: '', 
          api_key_plaintext: '',
          temperature: 0.5 
        },
  });

  const { register, handleSubmit, reset, formState: { errors } } = form;

  useEffect(() => {
    if (!open) return;
    
    if (mode === 'create') {
      reset({
        provider_type: providerTypes[0]?.value ?? '',
        model_name: '',
        api_key_plaintext: '',
        temperature: 0.5,
      });
    } else if (initialData) {
      reset({
        model_name: initialData.model_name,
        api_key_plaintext: '',
        temperature: initialData.settings?.temperature ?? 0.5,
        max_tokens: initialData.settings?.max_tokens,
        top_p: initialData.settings?.top_p,
      });
    }
  }, [open, mode, initialData, providerTypes, reset]);

  if (!open) return null;

  const onSubmit = handleSubmit(async (values) => {
    const { model_name, api_key_plaintext, temperature, max_tokens, top_p } = values;
    const settings = { 
      temperature, 
      ...(max_tokens !== undefined && max_tokens !== null ? { max_tokens } : {}), 
      ...(top_p !== undefined && top_p !== null ? { top_p } : {}) 
    };

    try {
      if (mode === 'create') {
        const { provider_type } = values;
        if (!provider_type) {
          error('Выберите тип провайдера');
          return;
        }
        await createProvider.mutateAsync({ 
          provider_type, 
          model_name, 
          api_key_plaintext: api_key_plaintext || '',
          settings 
        });
        success('Провайдер подключен');
      } else {
        if (!initialData) return;
        const data = { 
          model_name, 
          settings, 
          ...(api_key_plaintext?.trim() ? { api_key_plaintext } : {})
        };
        await updateProvider.mutateAsync({ id: initialData.id, data });
        success('Провайдер обновлён');
      }
      onOpenChange(false);
    } catch (err) {
      error(extractApiErrorMessage(err, 'Ошибка при сохранении провайдера'));
    }
  });

  const isSubmitting = isCreating || isUpdating;
  const currentTypeLabel =
    providerTypes.find((p) => p.value === initialData?.provider_type)?.label ??
    initialData?.provider_type;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">
            {mode === 'create' ? 'Подключить LLM-провайдера' : 'Редактировать провайдера'}
          </h2>
          <button onClick={() => onOpenChange(false)} className="p-1 rounded hover:bg-muted transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-4 space-y-4" autoComplete="off">
          {/* Тип провайдера — список приходит с бэка (GET /llm-provider-configs/supported-types),
              НЕ строится из уже созданных конфигураций (на пустом tenant их нет)
              и НЕ хардкодится на фронте (мог разойтись с тем, что бэк реально
              умеет создавать — см. app.integrations.llm._register()). */}
          {mode === 'create' && (
            <div className="space-y-1.5">
              <Label htmlFor="provider-type">Тип провайдера</Label>
              {isLoadingTypes ? (
                <p className="text-xs text-muted-foreground py-2">Загрузка списка провайдеров...</p>
              ) : providerTypes.length === 0 ? (
                <p className="text-xs text-destructive py-2">
                  Нет доступных типов провайдеров. Обратитесь к администратору.
                </p>
              ) : (
                <Select id="provider-type" {...register('provider_type')}>
                  {providerTypes.map((pt) => (
                    <option key={pt.value} value={pt.value}>
                      {pt.label}
                    </option>
                  ))}
                </Select>
              )}
              {errors.provider_type && (
                <p className="text-xs text-destructive">{errors.provider_type.message}</p>
              )}
            </div>
          )}

          {mode === 'edit' && initialData && (
            <div className="space-y-1.5">
              <Label>Тип провайдера</Label>
              <p className="px-3 py-2 rounded-md border bg-muted text-sm text-muted-foreground">
                {currentTypeLabel}
              </p>
            </div>
          )}

          {/* Название модели */}
          <div className="space-y-1.5">
            <Label htmlFor="model-name">Название модели</Label>
            <Input
              id="model-name"
              placeholder="Например: gpt-4.1"
              {...register('model_name')}
            />
            {errors.model_name && (
              <p className="text-xs text-destructive">{errors.model_name.message}</p>
            )}
          </div>

          {/* API-ключ */}
          <div className="space-y-1.5">
            <Label htmlFor="api-key">
              {mode === 'edit' ? 'API-ключ (пусто — не менять)' : 'API-ключ'}
            </Label>
            <Input
              id="api-key"
              type="text"
              placeholder={mode === 'edit' ? 'Введите новый ключ для замены' : 'sk-••••••••••••••••'}
              {...register('api_key_plaintext')}
            />
            {errors.api_key_plaintext && (
              <p className="text-xs text-destructive">{errors.api_key_plaintext.message}</p>
            )}
            {mode === 'edit' && (
              <p className="text-xs text-muted-foreground">Ключ шифруется при сохранении.</p>
            )}
          </div>

          {/* Temperature */}
          <div className="space-y-1.5">
            <Label htmlFor="temperature">Temperature</Label>
            <Input
              id="temperature"
              type="number"
              step="0.1"
              min="0"
              max="2"
              {...register('temperature', { valueAsNumber: true })}
            />
            {errors.temperature && (
              <p className="text-xs text-destructive">{errors.temperature.message}</p>
            )}
          </div>

          {/* Max tokens */}
          <div className="space-y-1.5">
            <Label htmlFor="max-tokens">Max tokens (необязательно)</Label>
            <Input
              id="max-tokens"
              type="number"
              step="1"
              min="1"
              placeholder="1000"
              {...register('max_tokens', {
                setValueAs: (value) => value === '' ? undefined : Number(value),
              })}
            />
            {errors.max_tokens && (
              <p className="text-xs text-destructive">{errors.max_tokens.message}</p>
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
              disabled={isSubmitting || (mode === 'create' && providerTypes.length === 0)}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isSubmitting ? 'Сохранение...' : mode === 'create' ? 'Подключить' : 'Сохранить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
