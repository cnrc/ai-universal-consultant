import { RefreshCw } from 'lucide-react';
import { Card, CardContent, Button } from '@/shared/components/ui';
import { OrderCard } from './OrderCard';
import { useOrders } from '../hooks/use-orders';

interface OrdersTabProps {
  dialogId: string;
  leadId: string;
  agentId: string;
}

export function OrdersTab({ dialogId }: OrdersTabProps) {
  const {
    orders,
    isLoading,
    isError,
    refetch,
    confirmOrder,
    cancelOrder,
    isConfirming,
    isCancelling,
  } = useOrders(dialogId);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-8">
        <div className="animate-pulse text-muted-foreground text-sm">Загрузка заказов...</div>
      </div>
    );
  }

  if (isError) {
    return (
      <div className="text-center py-8">
        <p className="text-sm text-muted-foreground">Ошибка загрузки заказов</p>
        <Button variant="outline" size="sm" className="mt-2" onClick={() => refetch()}>
          <RefreshCw className="w-3.5 h-3.5 mr-1" />
          Повторить
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-medium">Заказы</h3>
          <p className="text-xs text-muted-foreground">
            {orders.length} {orders.length === 1 ? 'заказ' : orders.length > 1 && orders.length < 5 ? 'заказа' : 'заказов'}
          </p>
        </div>
      </div>

      {orders.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center">
            <p className="text-sm text-muted-foreground">Заказов для этого чата пока нет</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3 max-h-96 overflow-y-auto pr-1">
          {orders.map((order) => (
            <OrderCard
              key={order.id}
              order={order}
              onConfirm={confirmOrder.mutateAsync}
              onCancel={cancelOrder.mutateAsync}
              isConfirming={isConfirming}
              isCancelling={isCancelling}
            />
          ))}
        </div>
      )}
    </div>
  );
}