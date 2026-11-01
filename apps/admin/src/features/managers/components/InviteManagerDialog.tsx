'use client';

import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useManagers } from '../hooks/use-managers';
import { ManagerFormFields } from './ManagerFormFields';
import type { ManagerWithInvite } from '../api/managers-api';
import { useToast } from '@/shared/hooks/use-toast';
import {
  managerContactSchema,
  normalizeTelegramUsername,
  extractApiErrorMessage,
  type ManagerContactValues,
} from '@/shared/lib/schemas';

interface InviteManagerDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onInvited: (result: ManagerWithInvite) => void;
}

export function InviteManagerDialog({ open, onOpenChange, onInvited }: InviteManagerDialogProps) {
  const { inviteManager } = useManagers(false);
  const { error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<ManagerContactValues>({
    resolver: zodResolver(managerContactSchema),
    defaultValues: { full_name: '', email: '', telegram_username: '' },
  });

  if (!open) return null;

  const close = () => {
    onOpenChange(false);
    reset();
  };

  const onSubmit = handleSubmit(async (values) => {
    try {
      const result = await inviteManager.mutateAsync({
        full_name: values.full_name,
        email: values.email,
        telegram_username: normalizeTelegramUsername(values.telegram_username),
      });
      close();
      onInvited(result);
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось пригласить менеджера'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Пригласить менеджера</h2>
          <button onClick={close} className="p-1 rounded hover:bg-muted transition-colors" aria-label="Закрыть">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-4 space-y-4">
          <ManagerFormFields register={register} errors={errors} idPrefix="invite" withEmail autoFocus />

          <p className="text-xs text-muted-foreground">
            Пароль не выдаётся: после приглашения вы получите одноразовую ссылку, по которой
            менеджер сам задаст пароль.
          </p>

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={close}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={inviteManager.isPending}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {inviteManager.isPending ? 'Отправка...' : 'Пригласить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
