'use client';

import { useMemo, useState } from 'react';
import dynamic from 'next/dynamic';
import { Search, Filter, X } from 'lucide-react';
import { useChats, useChatMessages, Chat, ChatMessage } from './hooks/use-chats';
import { ChatList } from './components/ChatList';
import { ChatWindow } from './components/ChatWindow';
import { OrdersTab } from '@/features/orders/components/OrdersTab';
import { Button, DataState } from '@/shared/components/ui';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';

const ClientCardModal = dynamic(
  () => import('./components/ClientCardModal').then((m) => m.ClientCardModal),
  { ssr: false }
);

export function ChatsPage() {
  const {
    chats,
    isLoading,
    isError,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
  } = useChats();

  usePagePerformance('chats', isLoading);
  const [selectedChat, setSelectedChat] = useState<Chat | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'closed' | 'escalated'>('all');
  const [showClientCard, setShowClientCard] = useState(false);
  const [showOrders, setShowOrders] = useState(false); // ← состояние на уровне страницы

  const messagesQuery = useChatMessages(selectedChat?.id ?? null);

  const selectedMessages = useMemo<ChatMessage[]>(
    () =>
      (messagesQuery.data ?? []).map((message) => ({
        id: message.id,
        role:
          message.role === 'assistant'
            ? 'assistant'
            : message.role === 'system'
              ? 'system'
              : 'user',
        content: message.content,
        created_at: message.created_at,
      })),
    [messagesQuery.data],
  );

  const selectedChatWithMessages = useMemo<Chat | null>(
    () =>
      selectedChat
        ? { ...selectedChat, messages: selectedMessages }
        : null,
    [selectedChat, selectedMessages],
  );

  const filtered = useMemo(() => {
    const query = searchQuery.toLowerCase();
    return chats.filter((chat) => {
      const matchesSearch =
        chat.lead_name.toLowerCase().includes(query) ||
        chat.lead_phone.includes(searchQuery);
      const matchesStatus = statusFilter === 'all' || chat.status === statusFilter;
      return matchesSearch && matchesStatus;
    });
  }, [chats, searchQuery, statusFilter]);

  const handleSendMessage = (chatId: string, message: string) => {
    console.log('Send message:', { chatId, message });
  };

  const handleShowClientCard = () => {
    setShowClientCard(true);
  };

  const displayChat = selectedChatWithMessages || selectedChat;

  return (
    <PagePerfProfiler id="chats">
    <div className="space-y-4 relative">
      <div>
        <h1 className="text-2xl font-bold">Чаты</h1>
        <p className="text-muted-foreground text-sm">
          Все диалоги с клиентами
        </p>
      </div>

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

      <div className="border rounded-lg overflow-hidden bg-background h-150 flex relative">
        {/* Список чатов */}
        <div className="w-full sm:w-80 border-r shrink-0 overflow-y-auto z-0">
          {isLoading || isError ? (
            <DataState
              isLoading={isLoading}
              isError={isError}
              onRetry={refetch}
              loadingLabel="Загружаем чаты…"
              errorLabel="Не удалось загрузить список чатов"
              minHeight="min-h-[300px]"
            />
          ) : (
            <ChatList
              chats={filtered}
              selectedId={selectedChat?.id || null}
              onSelect={setSelectedChat}
              hasNextPage={!!hasNextPage}
              isLoadingMore={isFetchingNextPage}
              onLoadMore={() => {
                void fetchNextPage();
              }}
            />
          )}
        </div>

        {/* Чат */}
        <div className="flex-1 hidden sm:flex flex-col min-w-0 z-0">
          {displayChat ? (
            <ChatWindow
              chat={displayChat}
              onSendMessage={handleSendMessage}
              onShowClientCard={handleShowClientCard}
              isLoading={messagesQuery.isLoading}
              leadId={displayChat.lead_id}
              agentId={displayChat.agent_id}
              onOrdersToggle={() => setShowOrders(!showOrders)}
              showOrders={showOrders}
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

        {/* Панель заказов — поверх списка чатов */}
        {showOrders && (
          <>
            <div 
              className="absolute inset-0 bg-black/30 z-10"
              onClick={() => setShowOrders(false)}
            />
            <div className="absolute left-0 top-0 bottom-0 w-80 bg-background shadow-xl z-20 border-r flex flex-col animate-slide-in">
              <div className="flex items-center justify-between p-4 border-b shrink-0">
                <h3 className="font-semibold text-sm">Заказы</h3>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setShowOrders(false)}
                  className="h-8 w-8 p-0"
                >
                  <X className="w-4 h-4" />
                </Button>
              </div>
              <div className="flex-1 overflow-y-auto p-4">
                {selectedChat ? (
                  <OrdersTab
                    dialogId={selectedChat.id}
                    leadId={selectedChat.lead_id}
                    agentId={selectedChat.agent_id}
                  />
                ) : (
                  <div className="text-center text-muted-foreground text-sm py-8">
                    Выберите чат для просмотра заказов
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>

      {showClientCard && selectedChat && (
        <ClientCardModal
          chat={selectedChat}
          onClose={() => setShowClientCard(false)}
        />
      )}
    </div>
    </PagePerfProfiler>
  );
}