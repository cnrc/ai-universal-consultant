
import { apiClient } from '@/api/client';

export interface OrderItem {
  id: string;
  customer_id: string;
  order_id: string;
  product_id?: string;
  service_id?: string;
  quantity: number;
  unit_price: number;
  created_at: string;
}

export interface PreliminaryOrder {
  id: string;
  customer_id: string;
  lead_id: string;
  total_amount: number;
  status: 'draft' | 'confirmed' | 'cancelled';
  created_at: string;
  updated_at: string;
  items: OrderItem[];
}

export interface OrderListResponse {
  orders: PreliminaryOrder[];
  total: number;
  skip: number;
  limit: number;
}

export interface GetOrdersParams {
  status?: 'draft' | 'confirmed' | 'cancelled' | string;
  skip?: number;
  limit?: number;
}

export interface ConfirmOrderResponse {
  order: PreliminaryOrder;
}

export interface EscalationEvent {
  id: string;
  customer_id: string;
  dialog_id: string;
  reason?: string;
  is_resolved: boolean;
  created_at: string;
  updated_at: string;
}

export interface EscalationListResponse {
  escalations: EscalationEvent[];
  total: number;
  skip: number;
  limit: number;
}

export interface GetEscalationsParams {
  status?: 'open' | 'in_progress' | 'resolved' | 'cancelled' | string;
  skip?: number;
  limit?: number;
}

export interface ResolveEscalationRequest {
  resolution_notes?: string;
}

export const ordersApi = {
  // Orders
  getOrders: (params: GetOrdersParams = {}) => {
    const searchParams = new URLSearchParams();
    
    if (params.status) {
      searchParams.append('status', params.status);
    }
    if (params.skip !== undefined) {
      searchParams.append('skip', String(params.skip));
    }
    if (params.limit !== undefined) {
      searchParams.append('limit', String(params.limit));
    }

    const queryString = searchParams.toString();
    const endpoint = queryString ? `/orders/?${queryString}` : '/orders/';
    
    return apiClient<OrderListResponse>(endpoint);
  },

  getOrder: (id: string) => apiClient<PreliminaryOrder>(`/orders/${id}`),

  confirmOrder: (id: string) =>
    apiClient<ConfirmOrderResponse>(`/orders/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  // Escalations
  getEscalations: (params: GetEscalationsParams = {}) => {
    const searchParams = new URLSearchParams();
    
    if (params.status) {
      searchParams.append('status', params.status);
    }
    if (params.skip !== undefined) {
      searchParams.append('skip', String(params.skip));
    }
    if (params.limit !== undefined) {
      searchParams.append('limit', String(params.limit));
    }

    const queryString = searchParams.toString();
    const endpoint = queryString ? `/escalations/?${queryString}` : '/escalations/';
    
    return apiClient<EscalationListResponse>(endpoint);
  },

  getEscalation: (id: string) => apiClient<EscalationEvent>(`/escalations/${id}`),

  resolveEscalation: (id: string, notes?: string) =>
    apiClient<EscalationEvent>(`/escalations/${id}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ resolution_notes: notes }),
    }),
};