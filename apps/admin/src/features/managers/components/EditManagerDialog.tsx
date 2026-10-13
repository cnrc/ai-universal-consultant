'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useManagers } from '../hooks/use-managers';
import { ManagerFormFields } from './ManagerFormFields';
import type { Manager } from '../api/managers-api';
import { useToast } from '@/shared/hooks/use-toast';
import {
  managerEditSchema,
  normalizeTelegramUsername,
  extractApiErrorMessage,
  type ManagerEditValues,
} from '@/shared/lib/schemas';

interface EditManagerDialogProps {
  manager: Manager | null;
  onClose: () => void;
}

export function EditManagerDialog({ manager, onClose }: EditManagerDialogProps) {
  const { updateManager } = useManagers(false);
  const { success, error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<ManagerEditValues>({
    resolver: zodResolver(managerEditSchema),
    defaultValues: { full_name: '', telegram_username: '' },
  });

  useEffect(() => {
    if (manager) {
      reset({
        full_name: manager.full_name ?? '',
        telegram_username: manager.telegram_username ?? '',
      });
    }
  }, [manager, reset]);

  if (!manager) return null;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await updateManager.mutateAsync({
        id: manager.id,
        data: {
          full_name: values.full_name,
          // null очищает контакт на сервере.
          telegram_username: normalizeTelegramUsername(values.telegram_username) ?? null,
        },
      });
      success('Профиль обновлён');
      onClose();
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось сохранить профиль'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Профиль менеджера</h2>
          <button onClick={onClose} className="p-1 rounded hover:bg-muted transition-colors" aria-label="Закрыть">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-4 space-y-4">
          <div className="text-sm">
            <div className="text-muted-foreground">Email</div>
            <div className="font-medium">{manager.email}</div>
          </div>

          <ManagerFormFields register={register} errors={errors} idPrefix="edit" autoFocus />

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={updateManager.isPending}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {updateManager.isPending ? 'Сохранение...' : 'Сохранить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
