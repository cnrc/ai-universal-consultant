
import { apiClient } from '@/api/client';
import type { Agent } from '@/features/agents/api/agents-api';
import type { DialogListResponse } from '@/features/chats/api/chats-api';
import type { PriceItem } from '@/features/pricing/api/pricing-api';
import type { KnowledgeDocument } from '@/features/knowledge/api/knowledge-api';

export interface AnalyticsOverview {
  totalRequests: number;
  successRate: number;
  errorRate: number;
  escalationRate: number;
  conversions: number;
  conversionRate: number;
  totalChats: number;
  activeChats: number;
  totalAgents: number;
  activeAgents: number;
  totalDocuments: number;
  totalPrices: number;
}

export interface DailyData {
  date: string;
  requests: number;
  errors: number;
  purchases: number;
}

export interface AgentStats {
  name: string;
  requests: number;
  success: number;
  escalations: number;
}

export interface ErrorStats {
  code: string;
  count: number;
  description: string;
}

export interface AnalyticsFilters {
  dateFrom?: string;
  dateTo?: string;
  agentId?: string;
}

export const analyticsApi = {
  getAgents: () => apiClient<Agent[]>('/agents/'),
  getDialogs: (limit?: number) => 
    apiClient<DialogListResponse>(`/dialogs/?limit=${limit || 500}`),
  getPrices: () => apiClient<PriceItem[]>('/prices/'),
  getDocuments: () => apiClient<KnowledgeDocument[]>('/knowledge/documents'),
};