'use client';

import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { useAgents } from '@/features/agents/hooks/use-agents';
import { useToast } from '@/shared/hooks/use-toast';

interface CreateKeyModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreate: (data: { agent_id: string; name: string }) => Promise<void>;
  isCreating: boolean;
}

export function CreateKeyModal({
  open,
  onOpenChange,
  onCreate,
  isCreating,
}: CreateKeyModalProps) {
  const { success, error } = useToast();
  const { agents, isLoading: agentsLoading } = useAgents();
  
  const [name, setName] = useState('');
  const [agentId, setAgentId] = useState('');

  useEffect(() => {
    if (open) {
      setName('');
      setAgentId('');
      if (agents.length > 0) {
        setAgentId(agents[0].id);
      }
    }
  }, [open, agents]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!agentId) {
      error('Выберите агента');
      return;
    }

    if (!name.trim()) {
      error('Введите название ключа');
      return;
    }

    try {
      await onCreate({ agent_id: agentId, name: name.trim() });
      success('API-ключ создан');
      onOpenChange(false);
    } catch {
      error('Ошибка при создании ключа');
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Создать API-ключ</h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="key-name" className="text-sm font-medium">
              Название ключа
            </label>
            <input
              id="key-name"
              type="text"
              placeholder="Например: Основной сайт"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
              autoFocus
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="key-agent" className="text-sm font-medium">
              Агент
            </label>
            <select
              id="key-agent"
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={agentsLoading || agents.length === 0}
              required
            >
              {agentsLoading ? (
                <option value="">Загрузка агентов...</option>
              ) : agents.length === 0 ? (
                <option value="">Нет доступных агентов</option>
              ) : (
                agents.map((agent) => (
                  <option key={agent.id} value={agent.id}>
                    {agent.name}
                  </option>
                ))
              )}
            </select>
            {agents.length === 0 && !agentsLoading && (
              <p className="text-xs text-destructive">
                Сначала создайте агента в разделе "Агенты"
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
              disabled={!name.trim() || !agentId || isCreating || agents.length === 0}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isCreating ? 'Создание...' : 'Создать ключ'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}