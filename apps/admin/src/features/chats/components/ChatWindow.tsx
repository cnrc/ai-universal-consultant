import { useRef, useEffect } from 'react';
import { Loader2, ShoppingBag } from 'lucide-react';
import { Chat } from '../hooks/use-chats';
import { ChatMessage } from './ChatMessage';
import { ChatStatusBadge } from './ChatStatusBadge';
import { Button } from '@/shared/components/ui';

interface ChatWindowProps {
  chat: Chat;
  onSendMessage?: (chatId: string, message: string) => void;
  onShowClientCard?: () => void;
  onOrdersToggle?: () => void;
  showOrders?: boolean;
  isLoading?: boolean;
  leadId?: string;
  agentId?: string;
}

export function ChatWindow({ 
  chat, 
  onShowClientCard, 
  onOrdersToggle,
  showOrders = false,
  isLoading = false,
}: ChatWindowProps) {
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [chat.messages]);

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={onShowClientCard}
            className="flex items-center gap-3 hover:opacity-80 transition-opacity"
          >
            <div className="w-8 h-8 rounded-full bg-primary/10 text-primary flex items-center justify-center font-semibold text-sm shrink-0">
              {chat.lead_name.charAt(0).toUpperCase()}
            </div>
            <div className="min-w-0">
              <div className="font-medium text-sm truncate">{chat.lead_name}</div>
              <div className="text-xs text-muted-foreground truncate">
                {chat.lead_phone}
              </div>
            </div>
          </button>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <Button
            size="sm"
            variant={showOrders ? 'default' : 'outline'}
            onClick={onOrdersToggle}
            className="gap-1.5"
          >
            <ShoppingBag className="w-4 h-4" />
            <span className="hidden sm:inline">Заказы</span>
          </Button>
          <ChatStatusBadge status={chat.status} />
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-2">
        {isLoading ? (
          <div className="flex items-center justify-center h-full text-muted-foreground">
            <Loader2 className="w-6 h-6 animate-spin" />
          </div>
        ) : chat.messages.length === 0 ? (
          <div className="flex items-center justify-center h-full text-muted-foreground text-sm">
            Нет сообщений
          </div>
        ) : (
          chat.messages.map((message) => (
            <ChatMessage key={message.id} message={message} />
          ))
        )}
        <div ref={messagesEndRef} />
      </div>
    </div>
  );
}