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
  user: 'bg-muted',
  assistant: 'bg-primary/10 text-primary',
  system: 'bg-blue-50 text-blue-700',
};

const ROLE_ALIGN: Record<ChatMessageType['role'], string> = {
  user: 'items-start',
  assistant: 'items-end',
  system: 'items-end',
};

export function ChatMessage({ message }: ChatMessageProps) {
  const formatTime = (date: string) => {
    return new Date(date).toLocaleTimeString('ru-RU', {
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const isUser = message.role === 'user';

  return (
    <div className={cn('flex flex-col w-full', ROLE_ALIGN[message.role])}>
      <div className={cn(
        'max-w-[80%] px-4 py-2 rounded-xl text-sm',
        ROLE_STYLES[message.role],
        isUser ? 'rounded-bl-none' : 'rounded-br-none'
      )}>
        <div className="font-medium text-xs opacity-70 mb-0.5">
          {ROLE_LABELS[message.role]}
        </div>
        <div className="whitespace-pre-wrap wrap-break-word">{message.content}</div>
        <div className="text-[10px] opacity-50 mt-1 text-right">
          {formatTime(message.created_at)}
        </div>
      </div>
    </div>
  );
}