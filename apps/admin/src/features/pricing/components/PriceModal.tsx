import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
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
  const [type, setType] = useState<'product' | 'service'>('product');
  const [selectedId, setSelectedId] = useState('');
  const [price, setPrice] = useState<string>('');
  const [currency, setCurrency] = useState('RUB');
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (initialData) {
      if (initialData.product_id) {
        setType('product');
        setSelectedId(initialData.product_id);
      } else if (initialData.service_id) {
        setType('service');
        setSelectedId(initialData.service_id);
      }
      setPrice(initialData.price.toString());
      setCurrency(initialData.currency || 'RUB');
    } else {
      setType('product');
      setSelectedId('');
      setPrice('');
      setCurrency('RUB');
    }
  }, [initialData, isOpen]);

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId) return;
    
    const parsedPrice = parseFloat(price);
    if (isNaN(parsedPrice) || parsedPrice < 0) return;
    const MAX_PRICE = 9999999999.99;
    if (parsedPrice > MAX_PRICE) {
      alert('Цена не может превышать 9,999,999,999.99');
      return;
    }

    setIsSubmitting(true);
    try {
      const data = {
        price: parsedPrice,
        currency: currency || 'RUB',
        ...(type === 'product' 
          ? { product_id: selectedId } 
          : { service_id: selectedId }
        ),
      };
      await onSave(data);
      onClose();
    } catch (error) {
      console.error('Save price error:', error);
    } finally {
      setIsSubmitting(false);
    }
  };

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
  const displayPrice = price ? parseFloat(price) : 0;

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

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {/* Тип: товар или услуга */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Тип позиции</label>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  setType('product');
                  setSelectedId('');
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
                  setType('service');
                  setSelectedId('');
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
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              required
              disabled={isPending}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed"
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
            {selectedId && (
              <div className="text-xs text-muted-foreground mt-1">
                Выбрано: {getSelectedName()}
              </div>
            )}
          </div>

          {/* Цена */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Цена *</label>
            <input
              type="number"
              value={price}
              onChange={(e) => {
                const val = e.target.value;
                if (val.length <= 15) {
                  setPrice(val);
                }
              }}
              min={0}
              max={9999999999.99}
              step={0.01}
              placeholder="0.00"
              required
              disabled={isPending}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed"
            />
            <div className="text-xs text-muted-foreground">
              {displayPrice === 0 ? 'Бесплатно' : `${displayPrice.toLocaleString('ru-RU')} ${currency}`}
            </div>
            <div className="text-[10px] text-muted-foreground">
              Максимальная цена: 9 999 999 999.99
            </div>
          </div>

          {/* Валюта */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Валюта</label>
            <select
              value={currency}
              onChange={(e) => setCurrency(e.target.value)}
              disabled={isPending}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 disabled:cursor-not-allowed"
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
              disabled={!selectedId || !price || isPending}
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