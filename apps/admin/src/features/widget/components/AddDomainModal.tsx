'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';
import { addDomainFormSchema, extractApiErrorMessage, type AddDomainFormValues } from '@/shared/lib/schemas';
import { ApiKey } from '../hooks/use-widget';

interface AddDomainModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  apiKeys: ApiKey[];
  onAdd: (data: { api_key_id: string; domain_name: string }) => Promise<void>;
  isAdding: boolean;
}

export function AddDomainModal({
  open,
  onOpenChange,
  apiKeys,
  onAdd,
  isAdding,
}: AddDomainModalProps) {
  const { success, error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<AddDomainFormValues>({
    resolver: zodResolver(addDomainFormSchema),
    defaultValues: { api_key_id: '', domain_name: '' },
  });

  useEffect(() => {
    if (open) {
      reset({ api_key_id: apiKeys[0]?.id || '', domain_name: '' });
    }
  }, [open, apiKeys, reset]);

  if (!open) return null;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await onAdd({
        api_key_id: values.api_key_id,
        domain_name: values.domain_name.trim(),
      });
      success('Домен добавлен');
      onOpenChange(false);
    } catch (err) {
      // Реальный текст ошибки API (например, "домен уже добавлен для этого ключа"),
      // а не общий хардкод-текст.
      error(extractApiErrorMessage(err, 'Ошибка при добавлении домена'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Добавить домен</h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="domain-key" className="text-sm font-medium">
              API-ключ
            </label>
            <select
              id="domain-key"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={apiKeys.length === 0}
              {...register('api_key_id')}
            >
              {apiKeys.length === 0 ? (
                <option value="">Нет доступных ключей</option>
              ) : (
                apiKeys.map((key) => (
                  <option key={key.id} value={key.id}>
                    {key.name} ({key.agent_name})
                  </option>
                ))
              )}
            </select>
            {errors.api_key_id ? (
              <p className="text-xs text-destructive">{errors.api_key_id.message}</p>
            ) : (
              apiKeys.length === 0 && (
                <p className="text-xs text-destructive">
                  Сначала создайте API-ключ в разделе "API-ключи"
                </p>
              )
            )}
          </div>

          <div className="space-y-2">
            <label htmlFor="domain-name" className="text-sm font-medium">
              Домен
            </label>
            <input
              id="domain-name"
              type="text"
              placeholder="example.com"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              autoFocus
              {...register('domain_name')}
            />
            {errors.domain_name ? (
              <p className="text-xs text-destructive">{errors.domain_name.message}</p>
            ) : (
              <p className="text-xs text-muted-foreground">
                Укажите домен без http:// и www
              </p>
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
              disabled={isAdding || apiKeys.length === 0}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isAdding ? 'Добавление...' : 'Добавить домен'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}