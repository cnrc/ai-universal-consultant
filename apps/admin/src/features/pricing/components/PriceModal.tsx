'use client';

import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';
import { priceFormSchema, extractApiErrorMessage, type PriceFormValues } from '@/shared/lib/schemas';
import { PriceItem } from '../hooks/use-pricing';

interface PriceModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSave: (data: {
    product_id?: string;
    service_id?: string;
    price: number;
    currency?: string;
  }) => Promise<void>;
  initialData?: PriceItem | null;
  products: Array<{ id: string; name: string; sku: string }>;
  services: Array<{ id: string; name: string }>;
  isLoading?: boolean;
}

export function PriceModal({
  isOpen,
  onClose,
  onSave,
  initialData,
  products,
  services,
  isLoading = false,
}: PriceModalProps) {
  const { error } = useToast();

  const {
    register,
    handleSubmit,
    reset,
    watch,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<PriceFormValues>({
    resolver: zodResolver(priceFormSchema),
    defaultValues: { type: 'product', selectedId: '', price: 0, currency: 'RUB' },
  });

  const type = watch('type');
  const selectedId = watch('selectedId');
  const price = watch('price');
  const currency = watch('currency');

  useEffect(() => {
    if (initialData) {
      if (initialData.product_id) {
        reset({
          type: 'product',
          selectedId: initialData.product_id,
          price: initialData.price,
          currency: initialData.currency || 'RUB',
        });
      } else if (initialData.service_id) {
        reset({
          type: 'service',
          selectedId: initialData.service_id,
          price: initialData.price,
          currency: initialData.currency || 'RUB',
        });
      }
    } else {
      reset({ type: 'product', selectedId: '', price: 0, currency: 'RUB' });
    }
  }, [initialData, isOpen, reset]);

  if (!isOpen) return null;

  const onSubmit = handleSubmit(async (values) => {
    try {
      const data = {
        price: values.price,
        currency: values.currency || 'RUB',
        ...(values.type === 'product'
          ? { product_id: values.selectedId }
          : { service_id: values.selectedId }),
      };
      await onSave(data);
      onClose();
    } catch (err) {
      console.error('Save price error:', err);
      error(extractApiErrorMessage(err, 'Ошибка при сохранении'));
    }
  });

  const getSelectedName = () => {
    if (type === 'product') {
      const product = products.find((p) => p.id === selectedId);
      return product ? `${product.name} (${product.sku})` : '';
    } else {
      const service = services.find((s) => s.id === selectedId);
      return service ? service.name : '';
    }
  };

  const isPending = isLoading || isSubmitting;
  const displayPrice = price || 0;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">
            {initialData ? 'Редактировать цену' : 'Создать цену'}
          </h2>
          <button
            onClick={onClose}
            className="p-1 rounded hover:bg-muted transition-colors"
            disabled={isPending}
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="p-6 space-y-4">
          {/* Тип: товар или услуга */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Тип позиции</label>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  setValue('type', 'product');
                  setValue('selectedId', '');
                }}
                disabled={isPending}
                className={`flex-1 px-3 py-2 border rounded-lg text-sm transition-colors ${
                  type === 'product'
                    ? 'border-primary bg-primary/10 text-primary'
                    : 'border-border hover:bg-muted'
                } disabled:opacity-50 disabled:cursor-not-allowed`}
              >
                Товар
              </button>
              <button
                type="button"
                onClick={() => {
                  setValue('type', 'service');
                  setValue('selectedId', '');
                }}
                disabled={isPending}
                className={`flex-1 px-3 py-2 border rounded-lg text-sm transition-colors ${
                  type === 'service'
                    ? 'border-primary bg-primary/10 text-primary'
                    : 'border-border hover:bg-muted'
                } disabled:opacity-50 disabled:cursor-not-allowed`}
              >
                Услуга
              </button>
            </div>
          </div>

          {/* Выбор товара/услуги */}
          <div className="space-y-2">
            <label className="text-sm font-medium">
              {type === 'product' ? 'Товар' : 'Услуга'} *
            </label>
            <select
              disabled={isPending}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed"
              {...register('selectedId')}
            >
              <option value="">Выберите {type === 'product' ? 'товар' : 'услугу'}</option>
              {type === 'product'
                ? products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.sku})
                    </option>
                  ))
                : services.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
            </select>
            {errors.selectedId ? (
              <p className="text-xs text-destructive">{errors.selectedId.message}</p>
            ) : (
              selectedId && (
                <div className="text-xs text-muted-foreground mt-1">
                  Выбрано: {getSelectedName()}
                </div>
              )
            )}
          </div>

          {/* Цена */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Цена *</label>
            <input
              type="number"
              min={0}
              max={9999999999.99}
              step={0.01}
              placeholder="0.00"
              disabled={isPending}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed"
              {...register('price', { valueAsNumber: true })}
            />
            {errors.price ? (
              <p className="text-xs text-destructive">{errors.price.message}</p>
            ) : (
              <div className="text-xs text-muted-foreground">
                {displayPrice === 0 ? 'Бесплатно' : `${displayPrice.toLocaleString('ru-RU')} ${currency}`}
              </div>
            )}
            <div className="text-[10px] text-muted-foreground">
              Максимальная цена: 9 999 999 999.99
            </div>
          </div>

          {/* Валюта */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Валюта</label>
            <select
              disabled={isPending}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed"
              {...register('currency')}
            >
              <option value="RUB">₽ RUB</option>
              <option value="USD">$ USD</option>
              <option value="EUR">€ EUR</option>
              <option value="KZT">₸ KZT</option>
            </select>
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={onClose}
              disabled={isPending}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={isPending}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
            >
              {isPending ? (
                <>
                  <span className="animate-spin">⏳</span>
                  {initialData ? 'Сохранение...' : 'Создание...'}
                </>
              ) : (
                initialData ? 'Сохранить' : 'Создать'
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}