import { memo, useState, useMemo } from 'react';
import { Chat } from '../hooks/use-chats';
import { ChatStatusBadge } from './ChatStatusBadge';

interface ChatListProps {
  chats: Chat[];
  selectedId: string | null;
  onSelect: (chat: Chat) => void;
  pageSize?: number;
}

export const ChatList = memo(function ChatList({
  chats,
  selectedId,
  onSelect,
  pageSize = 30,
}: ChatListProps) {
  const [visibleCount, setVisibleCount] = useState(pageSize);

  const visibleChats = useMemo(() => {
    return chats.slice(0, visibleCount);
  }, [chats, visibleCount]);

  const hasMore = visibleCount < chats.length;

  const handleLoadMore = () => {
    setVisibleCount((prev) => Math.min(prev + pageSize, chats.length));
  };

  const formatTime = (date: string) => {
    return new Date(date).toLocaleTimeString('ru-RU', {
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const getLastMessage = (chat: Chat) => {
    const last = chat.messages[chat.messages.length - 1];
    return last ? last.content : 'Нет сообщений';
  };

  const getInitials = (name: string) => {
    return name.charAt(0).toUpperCase();
  };

  if (chats.length === 0) {
    return (
      <div className="flex items-center justify-center h-full text-muted-foreground text-sm">
        Чатов нет
      </div>
    );
  }

  return (
    <div className="divide-y">
      {visibleChats.map((chat) => (
        <button
          key={chat.id}
          onClick={() => onSelect(chat)}
          className={`w-full text-left px-4 py-3 transition-colors hover:bg-muted/50 ${
            selectedId === chat.id ? 'bg-primary/5 border-l-3 border-primary' : ''
          }`}
        >
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-2 min-w-0">
              <div className="w-8 h-8 rounded-full bg-primary/10 text-primary flex items-center justify-center font-semibold text-sm shrink-0">
                {getInitials(chat.lead_name)}
              </div>
              <div className="min-w-0">
                <div className="font-medium text-sm truncate">{chat.lead_name}</div>
                <div className="text-xs text-muted-foreground truncate">
                  {chat.agent_name}
                </div>
              </div>
            </div>
            <div className="flex flex-col items-end gap-1 shrink-0 ml-2">
              <span className="text-xs text-muted-foreground">
                {formatTime(chat.updated_at)}
              </span>
              {chat.unread > 0 && (
                <span className="inline-flex items-center justify-center w-5 h-5 text-xs font-medium text-white bg-primary rounded-full">
                  {chat.unread}
                </span>
              )}
            </div>
          </div>
          <div className="flex items-center justify-between mt-1">
            <span className="text-xs text-muted-foreground truncate max-w-45">
              {getLastMessage(chat)}
            </span>
            <ChatStatusBadge status={chat.status} />
          </div>
        </button>
      ))}

      {hasMore && (
        <div className="p-3 text-center border-t bg-muted/20">
          <button
            onClick={handleLoadMore}
            className="text-xs text-primary font-medium hover:underline py-1 px-3 cursor-pointer"
          >
            Показать ещё ({chats.length - visibleCount} из {chats.length})
          </button>
        </div>
      )}
    </div>
  );
});