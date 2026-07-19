// src/features/chats/components/ChatMessage.tsx
import { cn } from '@/shared/lib/utils';
import { ChatMessage as ChatMessageType } from '../hooks/use-chats';

interface ChatMessageProps {
  message: ChatMessageType;
}

const ROLE_LABELS: Record<ChatMessageType['role'], string> = {
  user: 'Клиент',
  assistant: 'Бот',
  system: 'Менеджер',
};

const ROLE_STYLES: Record<ChatMessageType['role'], string> = {
  user: 'bg-muted self-start rounded-bl-none',
  assistant: 'bg-primary/10 text-primary self-end rounded-br-none',
  system: 'bg-blue-50 text-blue-800 self-end rounded-br-none',
};

export function ChatMessage({ message }: ChatMessageProps) {
  const formatTime = (date: string) => {
    return new Date(date).toLocaleTimeString('ru-RU', {
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  return (
    <div className={cn('max-w-[75%] px-4 py-2 rounded-xl text-sm', ROLE_STYLES[message.role])}>
      <div className="font-medium text-xs opacity-70 mb-0.5">
        {ROLE_LABELS[message.role]}
      </div>
      <div className="whitespace-pre-wrap wrap-break-word">{message.content}</div>
      <div className="text-[10px] opacity-50 mt-1 text-right">
        {formatTime(message.created_at)}
      </div>
    </div>
  );
}