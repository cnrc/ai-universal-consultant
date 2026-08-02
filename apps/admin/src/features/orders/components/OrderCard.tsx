import { useState } from 'react';
import { Check, X, Package, ChevronDown, ChevronUp } from 'lucide-react';
import { Card, CardContent, Badge, Button } from '@/shared/components/ui';
import { PreliminaryOrder } from '../api/orders-api';

interface OrderCardProps {
  order: PreliminaryOrder;
  onConfirm?: (id: string) => void;
  onCancel?: (id: string) => void;
  isConfirming?: boolean;
  isCancelling?: boolean;
}

const STATUS_MAP: Record<string, { label: string; variant: 'default' | 'success' | 'destructive' | 'warning' }> = {
  draft: { label: 'Черновик', variant: 'default' },
  confirmed: { label: 'Подтвержден', variant: 'success' },
  cancelled: { label: 'Отменен', variant: 'destructive' },
};

export function OrderCard({ order, onConfirm, onCancel, isConfirming, isCancelling }: OrderCardProps) {
  const [expanded, setExpanded] = useState(false);
  const status = STATUS_MAP[order.status] || STATUS_MAP.draft;

  const formatPrice = (price: number) => {
    return price.toLocaleString('ru-RU');
  };

  return (
    <Card className="hover:border-accent transition-colors">
      <CardContent className="p-4">
        <div className="flex items-start justify-between">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-3">
              <div className="p-1.5 rounded bg-muted">
                <Package className="w-4 h-4 text-muted-foreground" />
              </div>
              <div>
                <div className="font-medium text-sm truncate">
                  Заказ #{order.id.slice(0, 8)}
                </div>
                <div className="text-xs text-muted-foreground">
                  {new Date(order.created_at).toLocaleDateString('ru-RU', {
                    day: '2-digit',
                    month: '2-digit',
                    year: 'numeric',
                    hour: '2-digit',
                    minute: '2-digit',
                  })}
                </div>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Badge variant={status.variant}>{status.label}</Badge>
            <span className="font-semibold text-sm whitespace-nowrap">
              {formatPrice(order.total_amount)} {order.currency || 'RUB'}
            </span>
          </div>
        </div>

        {/* Кнопки действий */}
        <div className="flex items-center justify-between mt-3 pt-3 border-t">
          <button
            onClick={() => setExpanded(!expanded)}
            className="text-xs text-muted-foreground hover:text-foreground transition-colors inline-flex items-center gap-1"
          >
            {expanded ? (
              <>
                <ChevronUp className="w-3.5 h-3.5" />
                Скрыть позиции
              </>
            ) : (
              <>
                <ChevronDown className="w-3.5 h-3.5" />
                Показать позиции ({order.items.length})
              </>
            )}
          </button>

          <div className="flex items-center gap-1">
            {order.status === 'draft' && onConfirm && (
              <Button
                size="xs"
                variant="default"
                onClick={() => onConfirm(order.id)}
                disabled={isConfirming}
              >
                <Check className="w-3.5 h-3.5 mr-1" />
                Подтвердить
              </Button>
            )}
            {order.status === 'draft' && onCancel && (
              <Button
                size="xs"
                variant="destructive"
                onClick={() => onCancel(order.id)}
                disabled={isCancelling}
              >
                <X className="w-3.5 h-3.5 mr-1" />
                Отменить
              </Button>
            )}
          </div>
        </div>

        {/* Позиции заказа */}
        {expanded && (
          <div className="mt-3 pt-3 border-t space-y-2">
            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
              Позиции заказа
            </div>
            {order.items.map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between py-1.5 text-sm border-b border-border/50 last:border-0"
              >
                <div className="flex items-center gap-2">
                  <span className="text-muted-foreground text-xs">
                    {item.quantity}×
                  </span>
                  <span className="font-medium">{item.item_name}</span>
                  {item.sku && (
                    <span className="text-xs text-muted-foreground font-mono">
                      {item.sku}
                    </span>
                  )}
                  <Badge variant="outline" className="text-[10px] px-1.5 py-0">
                    {item.item_type === 'product' ? 'Товар' : 'Услуга'}
                  </Badge>
                </div>
                <div className="text-sm font-mono">
                  {formatPrice(item.total_price)} {item.currency || order.currency || 'RUB'}
                </div>
              </div>
            ))}
            <div className="flex justify-between pt-2 font-medium">
              <span className="text-sm">Итого</span>
              <span className="text-sm font-mono">
                {formatPrice(order.total_amount)} {order.currency || 'RUB'}
              </span>
            </div>
            {order.notes && (
              <div className="text-xs text-muted-foreground mt-1 pt-1 border-t border-border/30">
                {order.notes}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}