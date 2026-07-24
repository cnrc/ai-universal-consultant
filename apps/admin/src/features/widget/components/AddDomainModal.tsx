'use client';

import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';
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
  
  const [domainName, setDomainName] = useState('');
  const [apiKeyId, setApiKeyId] = useState('');

  useEffect(() => {
    if (open) {
      setDomainName('');
      if (apiKeys.length > 0) {
        setApiKeyId(apiKeys[0].id);
      }
    }
  }, [open, apiKeys]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!apiKeyId) {
      error('Выберите API-ключ');
      return;
    }

    if (!domainName.trim()) {
      error('Введите домен');
      return;
    }

    try {
      await onAdd({ 
        api_key_id: apiKeyId, 
        domain_name: domainName.trim() 
      });
      success('Домен добавлен');
      onOpenChange(false);
    } catch {
      error('Ошибка при добавлении домена');
    }
  };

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

        <form onSubmit={handleSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="domain-key" className="text-sm font-medium">
              API-ключ
            </label>
            <select
              id="domain-key"
              value={apiKeyId}
              onChange={(e) => setApiKeyId(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={apiKeys.length === 0}
              required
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
            {apiKeys.length === 0 && (
              <p className="text-xs text-destructive">
                Сначала создайте API-ключ в разделе "API-ключи"
              </p>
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
              value={domainName}
              onChange={(e) => setDomainName(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
              autoFocus
            />
            <p className="text-xs text-muted-foreground">
              Укажите домен без http:// и www
            </p>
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
              disabled={!domainName.trim() || !apiKeyId || isAdding || apiKeys.length === 0}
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