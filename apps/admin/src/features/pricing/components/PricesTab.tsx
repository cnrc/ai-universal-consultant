import { useState } from 'react';
import dynamic from 'next/dynamic';
import { Plus, Edit, Trash2 } from 'lucide-react';
import { Card, CardContent, Button } from '@/shared/components/ui';
import { PriceItem } from '../hooks/use-pricing';

const PriceModal = dynamic(
  () => import('./PriceModal').then((m) => m.PriceModal),
  { ssr: false },
);

interface PricesTabProps {
  prices: PriceItem[];
  products: Array<{ id: string; name: string; sku: string }>;
  services: Array<{ id: string; name: string }>;
  onAdd?: (data: { product_id?: string; service_id?: string; price: number; currency?: string }) => Promise<void>;
  onEdit?: (id: string, data: { product_id?: string; service_id?: string; price: number; currency?: string }) => Promise<void>;
  onDelete?: (id: string) => void;
  isCreating?: boolean;
  isUpdating?: boolean;
}

export function PricesTab({
  prices,
  products,
  services,
  onAdd,
  onEdit,
  onDelete,
  isCreating = false,
  isUpdating = false,
}: PricesTabProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editingPrice, setEditingPrice] = useState<PriceItem | null>(null);

  const getItemName = (price: PriceItem) => {
    if (price.product_id) {
      const product = products.find((p) => p.id === price.product_id);
      return product ? product.name : `Товар #${price.product_id.slice(0, 8)}`;
    }
    if (price.service_id) {
      const service = services.find((s) => s.id === price.service_id);
      return service ? service.name : `Услуга #${price.service_id.slice(0, 8)}`;
    }
    return '—';
  };

  const formatPrice = (price: number) => {
    if (price === 0) return 'Бесплатно';
    return price.toLocaleString('ru-RU');
  };

  const handleAdd = () => {
    setEditingPrice(null);
    setModalOpen(true);
  };

  const handleEdit = (price: PriceItem) => {
    setEditingPrice(price);
    setModalOpen(true);
  };

  const handleSave = async (data: {
    product_id?: string;
    service_id?: string;
    price: number;
    currency?: string;
  }) => {
    if (editingPrice) {
      await onEdit?.(editingPrice.id, data);
    } else {
      await onAdd?.(data);
    }
    setModalOpen(false);
    setEditingPrice(null);
  };

  const handleDelete = (id: string) => {
    if (window.confirm('Удалить цену?')) {
      onDelete?.(id);
    }
  };

  if (prices.length === 0) {
    return (
      <>
        <div className="text-center py-12 border rounded-lg">
          <p className="text-muted-foreground">Цены не добавлены</p>
          {onAdd && (
            <Button onClick={handleAdd} className="mt-3">
              <Plus className="w-4 h-4" /> Добавить цену
            </Button>
          )}
        </div>

        {/* Модалка */}
        {modalOpen && (
          <PriceModal
            isOpen
            onClose={() => {
              setModalOpen(false);
              setEditingPrice(null);
            }}
            onSave={handleSave}
            initialData={editingPrice}
            products={products}
            services={services}
            isLoading={isCreating || isUpdating}
          />
        )}
      </>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        {onAdd && (
          <Button onClick={handleAdd}>
            <Plus className="w-4 h-4" /> Добавить цену
          </Button>
        )}
      </div>

      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Позиция
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Цена
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Валюта
                  </th>
                  <th className="text-right py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Действия
                  </th>
                </tr>
              </thead>
              <tbody>
                {prices.map((price) => (
                  <tr key={price.id} className="border-t hover:bg-muted/50 transition-colors">
                    <td className="py-3 px-4 font-medium">{getItemName(price)}</td>
                    <td className="py-3 px-4 font-mono text-sm">{formatPrice(price.price)}</td>
                    <td className="py-3 px-4 text-muted-foreground">{price.currency}</td>
                    <td className="py-3 px-4 text-right">
                      <div className="flex justify-end gap-1">
                        {onEdit && (
                          <button
                            onClick={() => handleEdit(price)}
                            className="p-1 rounded hover:bg-muted transition-colors"
                            aria-label="Редактировать"
                          >
                            <Edit className="w-4 h-4" />
                          </button>
                        )}
                        {onDelete && (
                          <button
                            onClick={() => handleDelete(price.id)}
                            className="p-1 rounded hover:bg-muted transition-colors text-destructive"
                            aria-label="Удалить"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {/* Модалка */}
      {modalOpen && (
        <PriceModal
          isOpen
          onClose={() => {
            setModalOpen(false);
            setEditingPrice(null);
          }}
          onSave={handleSave}
          initialData={editingPrice}
          products={products}
          services={services}
          isLoading={isCreating || isUpdating}
        />
      )}
    </div>
  );
}