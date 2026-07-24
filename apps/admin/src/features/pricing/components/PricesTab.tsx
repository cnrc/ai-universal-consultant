// src/features/pricing/components/PricesTab.tsx
import { Plus, Edit, Trash2 } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import { PriceItem } from '../hooks/use-pricing';

interface PricesTabProps {
  prices: PriceItem[];
  onAdd?: () => void;
  onEdit?: (price: PriceItem) => void;
  onDelete?: (id: string) => void;
}

export function PricesTab({ prices, onAdd, onEdit, onDelete }: PricesTabProps) {
  const getItemName = (price: PriceItem) => {
    if (price.product_id) return `Товар #${price.product_id.slice(0, 8)}`;
    if (price.service_id) return `Услуга #${price.service_id.slice(0, 8)}`;
    return '—';
  };

  const formatPrice = (price: number) => {
    if (price === 0) return 'Бесплатно';
    return price.toLocaleString('ru-RU');
  };

  if (prices.length === 0) {
    return (
      <div className="text-center py-12 border rounded-lg">
        <p className="text-muted-foreground">Цены не добавлены</p>
        {onAdd && (
          <button
            onClick={onAdd}
            className="mt-3 inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
          >
            <Plus className="w-4 h-4" />
            Добавить цену
          </button>
        )}
      </div>
    );
  }

  return (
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
                  <td className="py-3 px-4 text-muted-foreground text-sm">
                    {price.organization_name}
                  </td>
                  <td className="py-3 px-4 text-right">
                    <div className="flex justify-end gap-1">
                      {onEdit && (
                        <button
                          onClick={() => onEdit(price)}
                          className="p-1 rounded hover:bg-muted transition-colors"
                          aria-label="Редактировать"
                        >
                          <Edit className="w-4 h-4" />
                        </button>
                      )}
                      {onDelete && (
                        <button
                          onClick={() => onDelete(price.id)}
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
  );
}