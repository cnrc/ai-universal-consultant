'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';
import { serviceFormSchema, extractApiErrorMessage, type ServiceFormValues } from '@/shared/lib/schemas';
import { Service } from '../hooks/use-pricing';

interface ServiceModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSave: (data: { name: string; description?: string; category?: string; duration_minutes?: number }) => Promise<void>;
  initialData?: Service | null;
}

export function ServiceModal({ isOpen, onClose, onSave, initialData }: ServiceModalProps) {
  const { error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<ServiceFormValues>({
    resolver: zodResolver(serviceFormSchema),
    defaultValues: { name: '', category: '', duration_minutes: 30, description: '' },
  });

  useEffect(() => {
    if (initialData) {
      reset({
        name: initialData.name || '',
        category: initialData.category || '',
        duration_minutes: initialData.duration_minutes ?? 30,
        description: initialData.description || '',
      });
    } else {
      reset({ name: '', category: '', duration_minutes: 30, description: '' });
    }
  }, [initialData, isOpen, reset]);

  if (!isOpen) return null;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await onSave({
        name: values.name.trim(),
        description: values.description?.trim(),
        category: values.category?.trim(),
        duration_minutes: values.duration_minutes,
      });
      onClose();
    } catch (err) {
      console.error('Failed to save service:', err);
      error(extractApiErrorMessage(err, 'Ошибка при сохранении'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">{initialData ? 'Редактировать услугу' : 'Создать услугу'}</h2>
          <button onClick={onClose} className="p-1 rounded hover:bg-muted transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-6 space-y-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">Название *</label>
            <input
              type="text"
              placeholder="Введите название услуги"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('name')}
            />
            {errors.name && <p className="text-xs text-destructive">{errors.name.message}</p>}
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Категория</label>
            <input
              type="text"
              placeholder="Сервис, Консультация..."
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('category')}
            />
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Длительность (минуты)</label>
            <input
              type="number"
              min={0}
              max={2147483647}
              step={1}
              placeholder="30"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('duration_minutes', {
                setValueAs: (value) => value === '' ? undefined : Number(value),
              })}
            />
            {errors.duration_minutes ? (
              <p className="text-xs text-destructive">{errors.duration_minutes.message}</p>
            ) : (
              <div className="text-[10px] text-muted-foreground">
                Максимальное значение: 2 147 483 647
              </div>
            )}
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Описание</label>
            <textarea
              placeholder="Описание услуги..."
              rows={3}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary resize-none"
              {...register('description')}
            />
          </div>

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
              disabled={isSubmitting}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isSubmitting ? 'Сохранение...' : (initialData ? 'Сохранить' : 'Создать')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
