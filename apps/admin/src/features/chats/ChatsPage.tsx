// src/features/chats/ChatsPage.tsx
'use client';

import { useState } from 'react';
import { Search, Filter } from 'lucide-react';
import { useChats, Chat } from './hooks/use-chats';
import { ChatList } from './components/ChatList';
import { ChatWindow } from './components/ChatWindow';
import { ClientCardModal } from './components/ClientCardModal';

export function ChatsPage() {
  const { chats, isLoading } = useChats();
  const [selectedChat, setSelectedChat] = useState<Chat | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'closed' | 'escalated'>('all');
  const [showClientCard, setShowClientCard] = useState(false);

  const filtered = chats.filter((chat) => {
    const matchesSearch =
      chat.lead_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      chat.lead_phone.includes(searchQuery);
    const matchesStatus = statusFilter === 'all' || chat.status === statusFilter;
    return matchesSearch && matchesStatus;
  });

  const handleSendMessage = (chatId: string, message: string) => {
    console.log('Send message:', { chatId, message });
    // TODO: API call
  };

  if (isLoading) {
    return <div className="text-center py-12">Загрузка...</div>;
  }

  return (
    <div className="space-y-4">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold">Чаты</h1>
        <p className="text-muted-foreground text-sm">
          Все диалоги с клиентами
        </p>
      </div>

      {/* Filters */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Поиск по имени или телефону..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-4 py-2 rounded-lg border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-muted-foreground" />
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as typeof statusFilter)}
            className="px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
          >
            <option value="all">Все статусы</option>
            <option value="active">Открытые</option>
            <option value="escalated">Эскалация</option>
            <option value="closed">Закрытые</option>
          </select>
        </div>
      </div>

      {/* Chat Container */}
      <div className="border rounded-lg overflow-hidden bg-background h-150 flex">
        <div className="w-full sm:w-80 border-r shrink-0 overflow-y-auto">
          <ChatList
            chats={filtered}
            selectedId={selectedChat?.id || null}
            onSelect={setSelectedChat}
          />
        </div>
        <div className="flex-1 hidden sm:flex flex-col min-w-0">
          {selectedChat ? (
            <ChatWindow
              chat={selectedChat}
              onSendMessage={handleSendMessage}
            />
          ) : (
            <div className="flex-1 flex items-center justify-center text-muted-foreground">
              <div className="text-center">
                <div className="text-4xl mb-2">💬</div>
                <p>Выберите чат</p>
                <p className="text-sm">Нажмите на чат слева, чтобы просмотреть диалог</p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Client Card Modal */}
      {showClientCard && selectedChat && (
        <ClientCardModal
          chat={selectedChat}
          onClose={() => setShowClientCard(false)}
        />
      )}
    </div>
  );
}