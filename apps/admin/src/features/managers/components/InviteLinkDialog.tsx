'use client';

import { Copy, X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';

interface InviteLinkDialogProps {
  /** null — диалог закрыт. */
  invite: { invite_url: string; expires_at: string } | null;
  /** Кому выдана ссылка (для подписи). */
  recipientLabel: string;
  onClose: () => void;
}

/**
 * Показывает одноразовую ссылку-приглашение. Ссылка существует только в
 * ответе на выдачу: на сервере хранится хэш, поэтому после закрытия окна
 * её не восстановить — можно лишь выдать новую.
 */
export function InviteLinkDialog({ invite, recipientLabel, onClose }: InviteLinkDialogProps) {
  const { success, error } = useToast();

  if (!invite) return null;

  const expires = new Date(invite.expires_at).toLocaleString('ru-RU');

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(invite.invite_url);
      success('Ссылка скопирована');
    } catch {
      error('Не удалось скопировать — выделите ссылку и скопируйте вручную');
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-lg">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Ссылка-приглашение</h2>
          <button
            onClick={onClose}
            className="p-1 rounded hover:bg-muted transition-colors"
            aria-label="Закрыть"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-4 space-y-4">
          <p className="text-sm">
            Передайте ссылку сотруднику <span className="font-medium">{recipientLabel}</span>.
            По ней он сам задаст пароль.
          </p>

          <div className="flex items-center gap-2">
            <input
              readOnly
              value={invite.invite_url}
              onFocus={(e) => e.currentTarget.select()}
              aria-label="Ссылка-приглашение"
              className="flex-1 px-3 py-2 border rounded-lg text-xs font-mono bg-muted"
            />
            <button
              onClick={handleCopy}
              className="p-2 border rounded-lg hover:bg-muted transition-colors shrink-0"
              aria-label="Копировать ссылку"
            >
              <Copy className="w-4 h-4" />
            </button>
          </div>

          <p className="text-xs text-muted-foreground">
            Ссылка одноразовая и действует до {expires}. Она показывается только сейчас —
            после закрытия окна её нельзя посмотреть снова, но можно выдать новую
            (кнопка «Отправить приглашение повторно»).
          </p>

          <div className="flex justify-end pt-2 border-t">
            <button
              onClick={onClose}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors"
            >
              Готово
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
