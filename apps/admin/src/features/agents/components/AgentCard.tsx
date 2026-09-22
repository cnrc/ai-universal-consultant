import { memo } from 'react';
import { Bot, Power, Edit, Trash2, MessageSquare } from 'lucide-react';
import { Card, CardContent, Skeleton } from '@/shared/components/ui';
import { Agent } from '../hooks/use-agents';
import { AgentStatusBadge } from './AgentStatusBadge';

interface AgentCardProps {
  agent: Agent;
  onToggle?: (id: string) => void;
  onEdit?: (agent: Agent) => void;
  onDelete?: (id: string) => void;
  onChats?: (id: string) => void;
}

export const AgentCard = memo(function AgentCard({
  agent,
  onToggle,
  onEdit,
  onDelete,
  onChats,
}: AgentCardProps) {
  return (
    <Card className="hover:shadow-md transition-shadow">
      <CardContent className="pt-6">
        <div className="flex justify-between items-start">
          <div>
            <div className="flex items-center gap-2">
              <Bot className="w-5 h-5 text-muted-foreground" />
              <span className="font-semibold">{agent.name}</span>
            </div>
            <div className="text-xs text-muted-foreground mt-1">
              {agent.organization_name}
            </div>
          </div>
          <AgentStatusBadge isActive={agent.is_active} />
        </div>

        <div className="mt-4 space-y-1 text-sm text-muted-foreground">
          <div>
            Тон общения:{' '}
            <span className="text-foreground">{agent.tone_of_voice || '—'}</span>
          </div>
          <div>
            LLM:{' '}
            <span className="text-foreground">
              {agent.provider_type && agent.model_name
                ? `${agent.provider_type} · ${agent.model_name}`
                : '—'}
            </span>
          </div>
          <div>
            Промпт:{' '}
            <span className="text-foreground">{agent.prompt_name || '—'}</span>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 mt-4 pt-4 border-t">
          {onChats && (
            <button
              onClick={() => onChats(agent.id)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border hover:bg-muted transition-colors"
            >
              <MessageSquare className="w-3.5 h-3.5" />
              Чаты
            </button>
          )}
          {onEdit && (
            <button
              onClick={() => onEdit(agent)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border hover:bg-muted transition-colors"
            >
              <Edit className="w-3.5 h-3.5" />
              Редактировать
            </button>
          )}
          {onToggle && (
            <button
              onClick={() => onToggle(agent.id)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border hover:bg-muted transition-colors"
            >
              <Power className="w-3.5 h-3.5" />
              {agent.is_active ? 'Отключить' : 'Включить'}
            </button>
          )}
          {onDelete && (
            <button
              onClick={() => onDelete(agent.id)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border hover:bg-destructive/10 text-destructive transition-colors ml-auto"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </CardContent>
    </Card>
  );
});

export function AgentCardSkeleton() {
  return (
    <Card>
      <CardContent className="pt-6 space-y-4">
        <div className="flex justify-between items-start">
          <div className="space-y-2">
            <Skeleton className="h-5 w-32" />
            <Skeleton className="h-3 w-20" />
          </div>
          <Skeleton className="h-5 w-16 rounded-full" />
        </div>
        <div className="space-y-2 pt-2">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-4 w-48" />
          <Skeleton className="h-4 w-36" />
        </div>
        <div className="flex gap-2 pt-4 border-t">
          <Skeleton className="h-7 w-16" />
          <Skeleton className="h-7 w-24" />
          <Skeleton className="h-7 w-20" />
        </div>
      </CardContent>
    </Card>
  );
}