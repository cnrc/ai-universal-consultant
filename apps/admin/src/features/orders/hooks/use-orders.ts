import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { ordersApi, OrderCreate, OrderUpdate } from '../api/orders-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';

export const ORDERS_QUERY_KEY = ['orders'];

export function useOrders(dialogId?: string) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const ordersQuery = useQuery({
    queryKey: [...ORDERS_QUERY_KEY, currentTenantId, dialogId],
    queryFn: async ({ signal }) => {
      const data = await ordersApi.getOrders(undefined, signal);
      return data.orders;
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const createOrder = useMutation({
    mutationFn: (data: OrderCreate) => ordersApi.createOrder(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ORDERS_QUERY_KEY });
    },
  });

  const updateOrder = useMutation({
    mutationFn: ({ id, data }: { id: string; data: OrderUpdate }) =>
      ordersApi.updateOrder(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ORDERS_QUERY_KEY });
    },
  });

  const confirmOrder = useMutation({
    mutationFn: (id: string) => ordersApi.confirmOrder(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ORDERS_QUERY_KEY });
    },
  });
  
  const cancelOrder = useMutation({
    mutationFn: (id: string) => ordersApi.cancelOrder(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ORDERS_QUERY_KEY });
    },
  });

  const orders = ordersQuery.data || [];
  const filteredOrders = dialogId
    ? orders.filter(order => order.dialog_id === dialogId)
    : orders;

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