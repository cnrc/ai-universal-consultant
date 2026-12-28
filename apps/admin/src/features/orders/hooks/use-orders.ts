import { useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { ordersApi, OrderCreate, OrderUpdate } from '../api/orders-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys } from '@/shared/lib/query-keys';

export const ORDERS_QUERY_KEY = queryKeys.orders.root;

export function useOrders(dialogId?: string) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  // Один кэш заказов на tenant: dialogId используется только для
  // клиентской фильтрации и не должен плодить отдельные запросы/копии.
  const ordersQuery = useQuery({
    queryKey: queryKeys.orders.list(currentTenantId),
    queryFn: async ({ signal }) => {
      const data = await ordersApi.getOrders(undefined, signal);
      return data.orders;
    },
    enabled: !isAdmin || !!currentTenantId,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.orders.root });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const createOrder = useMutation({
    mutationFn: (data: OrderCreate) => ordersApi.createOrder(data),
    onSuccess: invalidate,
  });

  const updateOrder = useMutation({
    mutationFn: ({ id, data }: { id: string; data: OrderUpdate }) =>
      ordersApi.updateOrder(id, data),
    onSuccess: invalidate,
  });

  const confirmOrder = useMutation({
    mutationFn: (id: string) => ordersApi.confirmOrder(id),
    onSuccess: invalidate,
  });

  const cancelOrder = useMutation({
    mutationFn: (id: string) => ordersApi.cancelOrder(id),
    onSuccess: invalidate,
  });

  const orders = ordersQuery.data || [];
  const filteredOrders = useMemo(
    () => (dialogId ? orders.filter((order) => order.dialog_id === dialogId) : orders),
    [orders, dialogId],
  );

  return {
    orders: filteredOrders,
    allOrders: orders,
    isLoading: ordersQuery.isLoading,
    isError: ordersQuery.isError,
    refetch: ordersQuery.refetch,
    createOrder,
    updateOrder,
    confirmOrder,
    cancelOrder,
    isCreating: createOrder.isPending,
    isUpdating: updateOrder.isPending,
    isConfirming: confirmOrder.isPending,
    isCancelling: cancelOrder.isPending,
  };
}
