'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';
import { productFormSchema, extractApiErrorMessage, type ProductFormValues } from '@/shared/lib/schemas';
import { Product } from '../hooks/use-pricing';

interface ProductModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSave: (data: { sku: string; name: string; description?: string; category?: string; unit?: string }) => Promise<void>;
  initialData?: Product | null;
  title?: string;
}

export function ProductModal({ isOpen, onClose, onSave, initialData, title = 'Товар' }: ProductModalProps) {
  const { error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<ProductFormValues>({
    resolver: zodResolver(productFormSchema),
    defaultValues: { sku: '', name: '', category: '', unit: 'шт.', description: '' },
  });

  useEffect(() => {
    if (initialData) {
      reset({
        sku: initialData.sku || '',
        name: initialData.name || '',
        category: initialData.category || '',
        unit: initialData.unit || 'шт.',
        description: initialData.description || '',
      });
    } else {
      reset({ sku: '', name: '', category: '', unit: 'шт.', description: '' });
    }
  }, [initialData, isOpen, reset]);

  if (!isOpen) return null;

  const onSubmit = handleSubmit(async (values) => {
    try {
      await onSave({
        sku: values.sku?.trim() || '',
        name: values.name.trim(),
        description: values.description?.trim(),
        category: values.category?.trim(),
        unit: values.unit,
      });
      onClose();
    } catch (err) {
      console.error('Failed to save product:', err);
      error(extractApiErrorMessage(err, 'Ошибка при сохранении'));
    }
  });

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">{initialData ? `Редактировать ${title}` : `Создать ${title}`}</h2>
          <button onClick={onClose} className="p-1 rounded hover:bg-muted transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-6 space-y-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">SKU</label>
            <input
              type="text"
              placeholder="SKU-0001"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('sku')}
            />
            {errors.sku && <p className="text-xs text-destructive">{errors.sku.message}</p>}
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Название *</label>
            <input
              type="text"
              placeholder="Введите название"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('name')}
            />
            {errors.name && <p className="text-xs text-destructive">{errors.name.message}</p>}
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Категория</label>
            <input
              type="text"
              placeholder="Электроника, Бытовая техника..."
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('category')}
            />
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Единица измерения</label>
            <select
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              {...register('unit')}
            >
              <option value="шт.">шт.</option>
              <option value="кг">кг</option>
              <option value="л">л</option>
              <option value="м">м</option>
              <option value="кв.м">кв.м</option>
              <option value="усл.">усл.</option>
              <option value="мес">мес</option>
              <option value="год">год</option>
            </select>
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Описание</label>
            <textarea
              placeholder="Краткое описание товара..."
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