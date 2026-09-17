import { cn } from '@/shared/lib/utils';
import type { DocumentStatus } from '../api/knowledge-api';

interface StatusConfig {
  label: string;
  color: string;
  dot: string;
}

const STATUS_CONFIG: Record<DocumentStatus, StatusConfig> = {
  uploaded: {
    label: 'Загружен',
    color: 'bg-gray-100 text-gray-800',
    dot: 'bg-gray-400',
  },
  parsing: {
    label: 'Парсинг',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500 animate-pulse',
  },
  parsed: {
    label: 'Разобран',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500',
  },
  chunking: {
    label: 'Чанкинг',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500 animate-pulse',
  },
  chunked: {
    label: 'Чанки завершены',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500',
  },
  embedding: {
    label: 'Векторизация',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500 animate-pulse',
  },
  embedded: {
    label: 'Векторизирован',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500 animate-pulse',
  },
  indexing: {
    label: 'Индексация',
    color: 'bg-blue-100 text-blue-800',
    dot: 'bg-blue-500 animate-pulse',
  },
  ready: {
    label: 'Готов',
    color: 'bg-green-100 text-green-800',
    dot: 'bg-green-500',
  },
  failed: {
    label: 'Ошибка',
    color: 'bg-red-100 text-red-800',
    dot: 'bg-red-500',
  },
};

interface DocumentStatusBadgeProps {
  status: DocumentStatus;
}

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
        className={cn('w-1.5 h-1.5 rounded-full mr-1.5', config.dot)}
      />
      {config.label}
    </span>
  );
}
