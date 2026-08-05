import { cn } from '@/shared/lib/utils';

interface DocumentStatusBadgeProps {
  status: 'pending' | 'processing' | 'ready' | 'error';
}

const STATUS_CONFIG: Record<DocumentStatusBadgeProps['status'], { label: string; color: string }> = {
  pending: { label: 'В очереди', color: 'bg-gray-100 text-gray-800' },
  processing: { label: 'Обрабатывается', color: 'bg-blue-100 text-blue-800' },
  ready: { label: 'Готов', color: 'bg-green-100 text-green-800' },
  error: { label: 'Ошибка', color: 'bg-red-100 text-red-800' },
};

export function DocumentStatusBadge({ status }: DocumentStatusBadgeProps) {
  const config = STATUS_CONFIG[status];

  return (
    <span
      className={cn(
        'inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium',
        config.color
      )}
    >
      <span
        className={cn(
          'w-1.5 h-1.5 rounded-full mr-1.5',
          status === 'pending' && 'bg-gray-400',
          status === 'processing' && 'bg-blue-500 animate-pulse',
          status === 'ready' && 'bg-green-500',
          status === 'error' && 'bg-red-500'
        )}
      />
      {config.label}
    </span>
  );
}