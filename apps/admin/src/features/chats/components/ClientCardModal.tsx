// src/features/chats/components/ClientCardModal.tsx
import { X, Phone, Mail, User } from 'lucide-react';
import { Chat } from '../hooks/use-chats';

interface ClientCardModalProps {
  chat: Chat;
  onClose: () => void;
}

export function ClientCardModal({ chat, onClose }: ClientCardModalProps) {
  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold flex items-center gap-2">
            <User className="w-5 h-5" />
            Карточка клиента
          </h2>
          <button
            onClick={onClose}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 space-y-4">
          <div className="flex items-center gap-4 pb-4 border-b">
            <div className="w-12 h-12 rounded-full bg-primary/10 text-primary flex items-center justify-center font-semibold text-xl">
              {chat.lead_name.charAt(0).toUpperCase()}
            </div>
            <div>
              <div className="font-semibold text-lg">{chat.lead_name}</div>
              <div className="text-sm text-muted-foreground">
                {chat.organization_name}
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center gap-3 text-sm">
              <Phone className="w-4 h-4 text-muted-foreground" />
              <span>{chat.lead_phone}</span>
            </div>
            <div className="flex items-center gap-3 text-sm">
              <Mail className="w-4 h-4 text-muted-foreground" />
              <span>{chat.lead_email}</span>
            </div>
          </div>

          <div className="pt-4 border-t">
            <div className="text-sm">
              <span className="text-muted-foreground">Агент:</span>{' '}
              <span className="font-medium">{chat.agent_name}</span>
            </div>
            <div className="text-sm mt-1">
              <span className="text-muted-foreground">Платформа:</span>{' '}
              <span className="font-medium capitalize">{chat.platform}</span>
            </div>
            <div className="text-sm mt-1">
              <span className="text-muted-foreground">Начало диалога:</span>{' '}
              <span className="font-medium">
                {new Date(chat.created_at).toLocaleDateString('ru-RU', {
                  day: '2-digit',
                  month: '2-digit',
                  year: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </span>
            </div>
          </div>

          <div className="pt-4 border-t">
            <label className="text-sm font-medium">Заметки</label>
            <textarea
              placeholder="Добавить заметку о клиенте..."
              className="w-full mt-1 `min-h-20 px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            />
            <button className="mt-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90">
              💾 Сохранить
            </button>
          </div>
        </div>

        <div className="flex justify-end p-4 border-t">
          <button
            onClick={onClose}
            className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
          >
            Закрыть
          </button>
        </div>
      </div>
    </div>
  );
}