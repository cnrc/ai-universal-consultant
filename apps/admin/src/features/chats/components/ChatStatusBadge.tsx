// src/features/chats/components/ChatStatusBadge.tsx
import { cn } from '@/shared/lib/utils';

interface ChatStatusBadgeProps {
  status: 'active' | 'closed' | 'escalated';
}

const STATUS_CONFIG: Record<ChatStatusBadgeProps['status'], { label: string; color: string; dot: string }> = {
  active: {
    label: 'Открыт',
    color: 'bg-green-100 text-green-800',
    dot: 'bg-green-500',
  },
  closed: {
    label: 'Закрыт',
    color: 'bg-gray-100 text-gray-800',
    dot: 'bg-gray-400',
  },
  escalated: {
    label: 'Эскалация',
    color: 'bg-red-100 text-red-800',
    dot: 'bg-red-500',
  },
};

export function ChatStatusBadge({ status }: ChatStatusBadgeProps) {
  const config = STATUS_CONFIG[status];

  return (
    <span
      className={cn(
        'inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium',
        config.color
      )}
    >
      <span className={cn('w-1.5 h-1.5 rounded-full mr-1.5', config.dot)} />
      {config.label}
    </span>
  );
}