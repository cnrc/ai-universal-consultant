'use client';

import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useOrganizations } from '../hooks/use-organizations';
import { useToast } from '@/shared/hooks/use-toast';
import {
  organizationFormSchema,
  extractApiErrorMessage,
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

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<OrganizationFormValues>({
    resolver: zodResolver(organizationFormSchema),
    defaultValues: { name: '', description: '', status: 'active' },
  });

  if (!open) return null;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await createOrganization.mutateAsync({
        name: values.name.trim(),
        description: values.description?.trim() || undefined,
        status: values.status,
      });
      success('Организация создана');
      onOpenChange(false);
      reset();
    } catch (err) {
      error(extractApiErrorMessage(err, 'Ошибка при создании организации'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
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
  );
}