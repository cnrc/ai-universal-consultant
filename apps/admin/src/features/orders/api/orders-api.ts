import { apiClient } from '@/api/client';

export interface OrderItem {
  id: string;
  customer_id: string;
  order_id: string;
  product_id?: string;
  service_id?: string;
  item_type: 'product' | 'service';  
  item_name: string;                  
  sku?: string;
  quantity: number;
  unit_price: number;
  total_price: number;              
  currency: string;                 
  created_at: string;
}

export interface PreliminaryOrder {
  id: string;
  customer_id: string;
  dialog_id: string;                 
  lead_id: string;
  agent_id: string;                
  status: 'draft' | 'confirmed' | 'cancelled';
  total_amount: number;
  currency: string;                
  notes?: string;                    
  confirmed_at?: string;           
  confirmed_by_user_id?: string;     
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
  message?: string;
}

export interface OrderItemCreate {
  item_type: 'product' | 'service';
  product_id?: string;
  service_id?: string;
  item_name: string;
  sku?: string;
  quantity: number;
  unit_price: number;
  total_price: number;
  currency?: string;
}

export interface OrderCreate {
  dialog_id: string;
  lead_id: string;
  agent_id: string;
  items: OrderItemCreate[];
  total_amount: number;
  currency?: string;
  notes?: string;
}

export interface OrderUpdate {
  status?: 'draft' | 'confirmed' | 'cancelled';
  notes?: string;
}

export interface EscalationEvent {
  id: string;
  customer_id: string;
  dialog_id: string;
  lead_id: string;
  agent_id: string;
  reason?: string;
  status: 'open' | 'in_progress' | 'resolved' | 'cancelled';
  resolved_at?: string;
  resolved_by_user_id?: string;
  resolution_notes?: string;    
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

  createOrder: (data: OrderCreate) =>
    apiClient<PreliminaryOrder>('/orders/', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  updateOrder: (id: string, data: OrderUpdate) =>
    apiClient<PreliminaryOrder>(`/orders/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  confirmOrder: (id: string) =>
    apiClient<ConfirmOrderResponse>(`/orders/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  deleteOrder: (id: string) =>
    apiClient<void>(`/orders/${id}`, {
      method: 'DELETE',
    }),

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