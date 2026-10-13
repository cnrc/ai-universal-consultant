'use client';

import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { useState } from 'react';
import { X } from 'lucide-react';
import { useOrganizations } from '../hooks/use-organizations';
import { ManagerFormFields } from '@/features/managers/components/ManagerFormFields';
import { InviteLinkDialog } from '@/features/managers/components/InviteLinkDialog';
import type { Invite } from '@/features/managers/api/managers-api';
import { useToast } from '@/shared/hooks/use-toast';
import {
  organizationFormSchema,
  extractApiErrorMessage,
  normalizeTelegramUsername,
  type OrganizationFormValues,
} from '@/shared/lib/schemas';

interface CreateOrganizationDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CreateOrganizationDialog({
  open,
  onOpenChange,
}: CreateOrganizationDialogProps) {
  const { createOrganization, isCreating } = useOrganizations();
  const { success, error } = useToast();
  // Ссылка первого менеджера показывается сразу после создания — позже её
  // восстановить нельзя (на сервере хранится только хэш токена).
  const [createdInvite, setCreatedInvite] = useState<{
    invite: Invite;
    recipientLabel: string;
  } | null>(null);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<OrganizationFormValues>({
    resolver: zodResolver(organizationFormSchema),
    defaultValues: {
      name: '',
      description: '',
      status: 'active',
      first_manager: { full_name: '', email: '', telegram_username: '' },
    },
  });

  const inviteDialog = (
    <InviteLinkDialog
      invite={createdInvite?.invite ?? null}
      recipientLabel={createdInvite?.recipientLabel ?? ''}
      onClose={() => setCreatedInvite(null)}
    />
  );

  if (!open) return inviteDialog;

  const onSubmit = handleSubmit(async (values) => {
    try {
      const created = await createOrganization.mutateAsync({
        name: values.name.trim(),
        description: values.description?.trim() || undefined,
        status: values.status,
        first_manager: {
          full_name: values.first_manager.full_name,
          email: values.first_manager.email,
          telegram_username: normalizeTelegramUsername(
            values.first_manager.telegram_username
          ),
        },
      });
      success('Организация и первый менеджер созданы');
      setCreatedInvite({
        invite: created.invite,
        recipientLabel: created.first_manager.full_name || created.first_manager.email,
      });
      onOpenChange(false);
      reset();
    } catch (err) {
      error(extractApiErrorMessage(err, 'Ошибка при создании организации'));
    }
  });

  return (
    <>
    {inviteDialog}
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Создать организацию</h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="org-name" className="text-sm font-medium">
              Название организации
            </label>
            <input
              id="org-name"
              type="text"
              placeholder="Например: ООО «Ромашка Ритейл»"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              autoFocus
              {...register('name')}
            />
            {errors.name && <p className="text-xs text-destructive">{errors.name.message}</p>}
          </div>

          <div className="space-y-2">
            <label htmlFor="org-desc" className="text-sm font-medium">
              Описание
            </label>
            <textarea
              id="org-desc"
              placeholder="Краткое описание организации"
              className="w-full min-h-20 px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('description')}
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="org-status" className="text-sm font-medium">
              Статус
            </label>
            <select
              id="org-status"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('status')}
            >
              <option value="active">Активна</option>
              <option value="archived">Архив</option>
            </select>
          </div>

          <div className="pt-2 border-t space-y-4">
            <div>
              <h3 className="text-sm font-semibold">Первый менеджер</h3>
              <p className="text-xs text-muted-foreground">
                Получит одноразовую ссылку-приглашение и сам задаст пароль.
              </p>
            </div>
            <ManagerFormFields
              register={register}
              errors={errors.first_manager ?? {}}
              prefix="first_manager."
              idPrefix="org-manager"
              withEmail
            />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={isCreating}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isCreating ? 'Создание...' : 'Создать организацию'}
            </button>
          </div>
        </form>
      </div>
    </div>
    </>
  );
}
