// src/features/agents/AgentsPage.tsx
'use client';

import { useState } from 'react';
import { Plus, Search } from 'lucide-react';
import { useAgents, Agent } from './hooks/use-agents';
import { AgentCard } from './components/AgentCard';

export function AgentsPage() {
  const { agents, isLoading } = useAgents();
  const [searchQuery, setSearchQuery] = useState('');

  const filtered = agents.filter(
    (agent) =>
      agent.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      agent.organization_name.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const handleToggle = (id: string) => {
    console.log('Toggle agent:', id);
  };

  const handleEdit = (agent: Agent) => {
    console.log('Edit agent:', agent);
  };

  const handleDelete = (id: string) => {
    console.log('Delete agent:', id);
  };

  const handleChats = (id: string) => {
    console.log('View chats for agent:', id);
  };

  if (isLoading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="h-48 animate-pulse bg-muted rounded-lg" />
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Агенты</h1>
          <p className="text-muted-foreground text-sm">
            Управление ИИ-консультантами
          </p>
        </div>
        <button className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90">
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

      {filtered.length === 0 ? (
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
            />
          ))}
        </div>
      )}
    </div>
  );
}