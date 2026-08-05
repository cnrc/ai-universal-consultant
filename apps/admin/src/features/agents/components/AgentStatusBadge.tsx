// src/features/agents/components/AgentStatusBadge.tsx
import { cn } from '@/shared/lib/utils';

interface AgentStatusBadgeProps {
  isActive: boolean;
}

export function AgentStatusBadge({ isActive }: AgentStatusBadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium',
        isActive
          ? 'bg-green-100 text-green-800'
          : 'bg-gray-100 text-gray-800'
      )}
    >
      <span
        className={cn(
          'w-1.5 h-1.5 rounded-full mr-1.5',
          isActive ? 'bg-green-500' : 'bg-gray-400'
        )}
      />
      {isActive ? 'Активен' : 'Выключен'}
    </span>
  );
}