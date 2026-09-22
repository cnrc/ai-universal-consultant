import { useState, useMemo, memo } from 'react';
import { Plus, Edit, Trash2 } from 'lucide-react';
import { Card, CardContent, Button, Pagination } from '@/shared/components/ui';
import { PriceItem } from '../hooks/use-pricing';
import { PriceModal } from './PriceModal';

interface PricesTabProps {
  prices: PriceItem[];
  products: Array<{ id: string; name: string; sku: string }>;
  services: Array<{ id: string; name: string }>;
  pageSize?: number;
  onAdd?: (data: { product_id?: string; service_id?: string; price: number; currency?: string }) => Promise<void>;
  onEdit?: (id: string, data: { product_id?: string; service_id?: string; price: number; currency?: string }) => Promise<void>;
  onDelete?: (id: string) => void;
  isCreating?: boolean;
  isUpdating?: boolean;
}

export const PricesTab = memo(function PricesTab({
  prices,
  products,
  services,
  pageSize = 10,
  onAdd,
  onEdit,
  onDelete,
  isCreating = false,
  isUpdating = false,
}: PricesTabProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editingPrice, setEditingPrice] = useState<PriceItem | null>(null);
  const [currentPage, setCurrentPage] = useState(1);

  const productsMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const p of products) {
      map.set(p.id, p.name);
    }
    return map;
  }, [products]);

  const servicesMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const s of services) {
      map.set(s.id, s.name);
    }
    return map;
  }, [services]);

  const totalPages = Math.ceil(prices.length / pageSize);
  const safeCurrentPage = Math.min(currentPage, Math.max(1, totalPages));

  const paginatedPrices = useMemo(() => {
    const startIndex = (safeCurrentPage - 1) * pageSize;
    return prices.slice(startIndex, startIndex + pageSize);
  }, [prices, safeCurrentPage, pageSize]);

  const getItemName = (price: PriceItem) => {
    if (price.product_id) {
      const name = productsMap.get(price.product_id);
      return name || `Товар #${price.product_id.slice(0, 8)}`;
    }
    if (price.service_id) {
      const name = servicesMap.get(price.service_id);
      return name || `Услуга #${price.service_id.slice(0, 8)}`;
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
        <PriceModal
          isOpen={modalOpen}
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
                {paginatedPrices.map((price) => (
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

        <Pagination
          currentPage={safeCurrentPage}
          totalItems={prices.length}
          pageSize={pageSize}
          onPageChange={setCurrentPage}
          className="px-4 pb-2"
        />

      {/* Модалка */}
      <PriceModal
        isOpen={modalOpen}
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
    </div>
  );
});