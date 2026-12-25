'use client';

import { useState } from 'react';
import { Plus, Search, Bot } from 'lucide-react';
import { useAgents, Agent } from './hooks/use-agents';
import { AgentCard } from './components/AgentCard';
import dynamic from 'next/dynamic';
import { useToast } from '@/shared/hooks/use-toast';
import { DataState } from '@/shared/components/ui';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { CAPABILITIES } from '@/shared/lib/capabilities';

const AgentFormModal = dynamic(
  () => import('./components/AgentFormModal').then((mod) => mod.AgentFormModal),
  { ssr: false }
);

const TelegramConnectionDialog = dynamic(
  () =>
    import('@/features/telegram/components/TelegramConnectionDialog').then(
      (mod) => mod.TelegramConnectionDialog
    ),
  { ssr: false }
);

export function AgentsPage() {
  const { success, error } = useToast();
  const { isAdmin, hasCapability } = useAuth();
  const canManageIntegrations = isAdmin || hasCapability(CAPABILITIES.INTEGRATIONS_MANAGE);
  const [telegramAgent, setTelegramAgent] = useState<Agent | null>(null);
  const { agents, isLoading, isError, refetch, deleteAgent, toggleAgent } = useAgents();

  usePagePerformance('agents', isLoading);
  const [searchQuery, setSearchQuery] = useState('');
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [editingAgent, setEditingAgent] = useState<Agent | null>(null);

  const filtered = agents.filter(
    (agent) =>
      agent.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      agent.organization_name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const handleToggle = async (id: string) => {
    const agent = agents.find((a) => a.id === id);
    if (!agent) return;
    try {
      await toggleAgent.mutateAsync({ id, is_active: !agent.is_active });
      success(`Агент ${agent.is_active ? 'отключен' : 'включен'}`);
    } catch {
      error('Ошибка при изменении статуса агента');
    }
  };

  const handleEdit = (agent: Agent) => {
    setEditingAgent(agent);
  };

  const handleDelete = async (id: string) => {
    if (!confirm('Удалить агента?')) return;
    try {
      await deleteAgent.mutateAsync(id);
      success('Агент удален');
    } catch {
      error('Ошибка при удалении агента');
    }
  };

  const handleChats = (id: string) => {
    window.location.href = `/chats?agentId=${id}`;
  };

  return (
    <PagePerfProfiler id="agents">
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Агенты</h1>
          <p className="text-muted-foreground text-sm">
            Управление ИИ-консультантами
          </p>
        </div>
        <button
          onClick={() => setIsCreateOpen(true)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
        >
          <Plus className="w-4 h-4" />
          Создать агента
        </button>
      </div>

      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
        <input
          type="text"
          placeholder="Поиск по названию или организации..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="w-full pl-9 pr-4 py-2 rounded-lg border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
        />
      </div>

      {/* ✅ Показываем сообщение, но не блокируем интерфейс */}
      {isLoading || isError ? (
        <DataState
          isLoading={isLoading}
          isError={isError}
          onRetry={refetch}
          loadingLabel="Загружаем агентов…"
          errorLabel="Не удалось загрузить список агентов"
        />
      ) : agents.length === 0 && !isLoading ? (
        <div className="flex flex-col items-center justify-center py-12 border rounded-lg text-center">
          <Bot className="w-12 h-12 text-muted-foreground mb-4" />
          <p className="text-muted-foreground mb-2">Нет агентов в текущей организации</p>
          <p className="text-sm text-muted-foreground/70">
            Создайте первого агента, чтобы начать работу
          </p>
        </div>
      ) : filtered.length === 0 && agents.length > 0 ? (
        <div className="text-center py-12 border rounded-lg">
          <p className="text-muted-foreground">Агенты не найдены</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {filtered.map((agent) => (
            <AgentCard
              key={agent.id}
              agent={agent}
              onToggle={handleToggle}
              onEdit={handleEdit}
              onDelete={handleDelete}
              onChats={handleChats}
              onTelegram={canManageIntegrations ? setTelegramAgent : undefined}
            />
          ))}
        </div>
      )}

      <AgentFormModal
        open={isCreateOpen}
        onOpenChange={setIsCreateOpen}
        mode="create"
      />

      {telegramAgent && (
        <TelegramConnectionDialog
          agentId={telegramAgent.id}
          agentName={telegramAgent.name}
          open
          onOpenChange={() => setTelegramAgent(null)}
        />
      )}

      {editingAgent && (
        <AgentFormModal
          open={!!editingAgent}
          onOpenChange={() => setEditingAgent(null)}
          mode="edit"
          initialData={editingAgent}
        />
      )}
    </div>
    </PagePerfProfiler>
  );
}