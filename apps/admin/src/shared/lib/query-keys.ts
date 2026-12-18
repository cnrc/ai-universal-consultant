/**
 * Единая фабрика queryKey для TanStack Query.
 *
 * Правила:
 * - у каждого ресурса один корневой префикс, чтобы инвалидация работала
 *   на всех страницах, которые используют этот ресурс;
 * - tenantId входит в каждый tenant-зависимый ключ (изоляция организаций);
 * - фильтры попадают в ключ только если реально уходят в API и влияют
 *   на ответ.
 */
export const queryKeys = {
  organization: {
    root: ['organization'] as const,
    my: ['organization', 'my'] as const,
    detailRoot: ['organization', 'detail'] as const,
    detail: (tenantId: string | null) =>
      ['organization', 'detail', tenantId] as const,
  },
  organizations: {
    root: ['organizations'] as const,
    list: ['organizations', 'list'] as const,
    agentsCount: ['organizations', 'agents-count'] as const,
  },
  agents: {
    root: ['agents'] as const,
    listRoot: ['agents', 'list'] as const,
    list: (tenantId: string | null) =>
      ['agents', 'list', tenantId] as const,
    detail: (id: string) => ['agents', 'detail', id] as const,
  },
  llm: {
    root: ['llm'] as const,
    providersRoot: ['llm', 'providers'] as const,
    providers: (tenantId: string | null) =>
      ['llm', 'providers', tenantId] as const,
    supportedTypes: ['llm', 'supported-types'] as const,
  },
  prompts: {
    root: ['prompts'] as const,
    listRoot: ['prompts', 'list'] as const,
    list: (tenantId: string | null) =>
      ['prompts', 'list', tenantId] as const,
  },
  knowledge: {
    root: ['knowledge'] as const,
    documentsRoot: ['knowledge', 'documents'] as const,
    documents: (tenantId: string | null) =>
      ['knowledge', 'documents', tenantId] as const,
    content: (documentId: string | null) =>
      ['knowledge', 'content', documentId] as const,
  },
  pricing: {
    root: ['pricing'] as const,
    productsRoot: ['pricing', 'products'] as const,
    products: (tenantId: string | null, category?: string) =>
      ['pricing', 'products', tenantId, category ?? 'all'] as const,
    servicesRoot: ['pricing', 'services'] as const,
    services: (tenantId: string | null, category?: string) =>
      ['pricing', 'services', tenantId, category ?? 'all'] as const,
    pricesRoot: ['pricing', 'prices'] as const,
    prices: (tenantId: string | null) =>
      ['pricing', 'prices', tenantId] as const,
    whitelistRoot: ['pricing', 'whitelist'] as const,
    whitelist: (tenantId: string | null) =>
      ['pricing', 'whitelist', tenantId] as const,
    importStatusRoot: ['pricing', 'import-status'] as const,
    importStatus: (taskId: string | null) =>
      ['pricing', 'import-status', taskId] as const,
  },
  dialogs: {
    root: ['dialogs'] as const,
    listRoot: ['dialogs', 'list'] as const,
    list: (tenantId: string | null, pageSize: number) =>
      ['dialogs', 'list', tenantId, pageSize] as const,
    messagesRoot: ['dialogs', 'messages'] as const,
    messages: (dialogId: string | null) =>
      ['dialogs', 'messages', dialogId] as const,
  },
  orders: {
    root: ['orders'] as const,
    listRoot: ['orders', 'list'] as const,
    list: (tenantId: string | null) => ['orders', 'list', tenantId] as const,
  },
  escalations: {
    root: ['escalations'] as const,
    listRoot: ['escalations', 'list'] as const,
    list: (tenantId: string | null, status?: string) =>
      ['escalations', 'list', tenantId, status ?? 'all'] as const,
  },
  widget: {
    root: ['widget'] as const,
    keysRoot: ['widget', 'keys'] as const,
    keys: (tenantId: string | null) =>
      ['widget', 'keys', tenantId] as const,
    domainsRoot: ['widget', 'domains'] as const,
    domains: (tenantId: string | null, keyId: string) =>
      ['widget', 'domains', tenantId, keyId] as const,
  },
  managers: {
    root: ['managers'] as const,
    list: (tenantId: string | null) =>
      ['managers', 'list', tenantId] as const,
  },
  dashboard: {
    root: ['dashboard'] as const,
    summaryRoot: ['dashboard', 'summary'] as const,
    summary: (tenantId: string | null) =>
      ['dashboard', 'summary', tenantId] as const,
  },
  analytics: {
    root: ['analytics'] as const,
    agents: (tenantId: string | null) =>
      ['analytics', 'agents', tenantId] as const,
    dialogs: (tenantId: string | null, limit: number) =>
      ['analytics', 'dialogs', tenantId, limit] as const,
    prices: (tenantId: string | null) =>
      ['analytics', 'prices', tenantId] as const,
  },
  telegram: {
    root: ['telegram-connection'] as const,
    connection: (tenantId: string | null, agentId: string) =>
      ['telegram-connection', tenantId, agentId] as const,
  },
  tasks: {
    root: ['background-operations'] as const,
    overview: (tenantId: string | null) =>
      ['background-operations', tenantId] as const,
  },
} as const;
