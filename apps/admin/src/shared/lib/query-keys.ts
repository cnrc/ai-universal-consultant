/**
 * Единая фабрика ключей запросов для TanStack Query.
 *
 * Обеспечивает согласованное кэширование между страницами, устраняя дублирование
 * запросов к одним и тем же эндпоинтам.
 */

export const queryKeys = {

  organizations: {
    all: ['organizations'] as const,
    list: () => [...queryKeys.organizations.all, 'list'] as const,
    me: () => [...queryKeys.organizations.all, 'me'] as const,
    detail: (id: string | null | undefined) => [...queryKeys.organizations.all, 'detail', id || ''] as const,
    agentsCount: (id: string | null | undefined) => [...queryKeys.organizations.all, 'agents-count', id || ''] as const,
  },

  agents: {
    all: ['agents'] as const,
    list: (tenantId: string | null | undefined) => [...queryKeys.agents.all, 'list', tenantId || ''] as const,
    detail: (id: string) => [...queryKeys.agents.all, 'detail', id] as const,
  },

  llm: {
    all: ['llm'] as const,
    list: () => [...queryKeys.llm.all, 'list'] as const,
  },

  prompts: {
    all: ['prompts'] as const,
    list: (tenantId: string | null | undefined) => [...queryKeys.prompts.all, 'list', tenantId || ''] as const,
  },

  knowledge: {
    all: ['knowledge'] as const,
    documents: (tenantId: string | null | undefined) => [...queryKeys.knowledge.all, 'documents', tenantId || ''] as const,
  },

  pricing: {
    all: ['pricing'] as const,
    products: (tenantId: string | null | undefined, params?: { search?: string; category?: string }) =>
      [...queryKeys.pricing.all, 'products', tenantId || '', params?.search || '', params?.category || ''] as const,
    services: (tenantId: string | null | undefined, params?: { search?: string; category?: string }) =>
      [...queryKeys.pricing.all, 'services', tenantId || '', params?.search || '', params?.category || ''] as const,
    prices: (tenantId: string | null | undefined) => [...queryKeys.pricing.all, 'prices', tenantId || ''] as const,
    whitelist: (tenantId: string | null | undefined) => [...queryKeys.pricing.all, 'whitelist', tenantId || ''] as const,
  },

  chats: {
    all: ['chats'] as const,
    list: (tenantId: string | null | undefined, params?: { limit?: number; status?: string }) =>
      [...queryKeys.chats.all, 'list', tenantId || '', params?.limit || 100, params?.status || 'all'] as const,
    detail: (dialogId: string) => [...queryKeys.chats.all, 'detail', dialogId] as const,
    messages: (dialogId: string | null | undefined) => [...queryKeys.chats.all, 'messages', dialogId || ''] as const,
  },

  widget: {
    all: ['widget'] as const,
    keys: (tenantId: string | null | undefined) => [...queryKeys.widget.all, 'keys', tenantId || ''] as const,
    domains: (tenantId: string | null | undefined) => [...queryKeys.widget.all, 'domains', tenantId || ''] as const,
  },

  orders: {
    all: ['orders'] as const,
    list: (tenantId: string | null | undefined, dialogId?: string) =>
      [...queryKeys.orders.all, 'list', tenantId || '', dialogId || ''] as const,
  },

  escalations: {
    all: ['escalations'] as const,
    list: (tenantId: string | null | undefined) => [...queryKeys.escalations.all, 'list', tenantId || ''] as const,
  },
} as const;

export const STALE_TIMES = {
  ORGANIZATIONS: 60_000,
  AGENTS: 30_000,
  PRICING: 60_000,
  KNOWLEDGE: 30_000,
  CHATS: 15_000,
  MESSAGES: 30_000,
  WIDGET: 60_000,
} as const;
