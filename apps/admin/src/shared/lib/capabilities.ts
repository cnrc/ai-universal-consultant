/**
 * Зеркало backend-перечисления `app.core.capabilities.Capability`.
 *
 * Единственный источник правды для авторизации — backend
 * (`app/core/capabilities.py`, ROLE_CAPABILITIES). Этот файл лишь
 * даёт типобезопасные константы для UI-проверок (скрытие пунктов
 * меню, недоступные действия) и не должен использоваться как
 * механизм защиты — реальную проверку прав всегда выполняет backend.
 *
 * При изменении списка capabilities на backend обязательно
 * синхронизировать это перечисление.
 */
export const CAPABILITIES = {
  CHATS_READ: 'chats.read',
  CHATS_REPLY: 'chats.reply',

  KNOWLEDGE_READ: 'knowledge.read',
  KNOWLEDGE_WRITE: 'knowledge.write',

  PRICING_READ: 'pricing.read',
  PRICING_WRITE: 'pricing.write',

  ANALYTICS_READ: 'analytics.read',

  AGENTS_READ: 'agents.read',
  AGENTS_MANAGE: 'agents.manage',

  PROMPTS_READ: 'prompts.read',
  PROMPTS_MANAGE: 'prompts.manage',

  INTEGRATIONS_MANAGE: 'integrations.manage',

  USERS_MANAGE: 'users.manage',
  ROLES_MANAGE: 'roles.manage',
} as const;

export type Capability = (typeof CAPABILITIES)[keyof typeof CAPABILITIES];
