/**
 * Zod-схемы для всех CRUD-форм проекта.
 * Используются вместе с react-hook-form + @hookform/resolvers/zod.
 *
 * Acceptance criteria (задача): "Перевести CRUD-формы на Zod".
 * Каждая схема сверена с реальными полями соответствующего компонента —
 * НЕ придумана заранее, а списана с actual handleSubmit/useState в форме.
 */

import { z } from 'zod';

export function createLlmProviderCreateSchema(allowedTypes: string[]) {
  return z.object({
    provider_type: z
      .string()
      .min(1, 'Выберите тип провайдера')
      .refine((v) => allowedTypes.length === 0 || allowedTypes.includes(v), {
        message: 'Неизвестный тип провайдера',
      }),
    model_name: z.string().min(1, 'Название модели обязательно').max(100),
    api_key_plaintext: z.string().min(1, 'API-ключ обязателен'),
    temperature: z.number().min(0).max(2),
    max_tokens: z.number().int().positive().optional(),
    top_p: z.number().min(0).max(1).optional(),
  });
}

export const llmProviderUpdateSchema = z.object({
  model_name: z.string().min(1, 'Название модели обязательно').max(100),
  api_key_plaintext: z.string().optional(),
  temperature: z.number().min(0).max(2),
  max_tokens: z.number().int().positive().optional(),
  top_p: z.number().min(0).max(1).optional(),
});

export type LLMProviderCreateValues = {
  provider_type: string;
  model_name: string;
  api_key_plaintext: string;
  temperature: number;
  max_tokens?: number;
  top_p?: number;
};

export type LLMProviderUpdateValues = z.infer<typeof llmProviderUpdateSchema>;

export type LLMProviderFormValues = {
  provider_type?: string;
  model_name: string;
  api_key_plaintext?: string;
  temperature: number;
  max_tokens?: number;
  top_p?: number;
};

// ─── Agent ────────────────────────────────────────────────────────────────────
// Поля: name (обязательно), tone_of_voice (select, необязателен),
// provider_config_id / prompt_template_id (select, необязательны — агент
// может быть создан без них, просто не будет отвечать), is_active (checkbox).

export const agentFormSchema = z.object({
  name: z.string().min(1, 'Название агента обязательно').max(100),
  tone_of_voice: z.string().optional(),
  provider_config_id: z.string().optional(),
  prompt_template_id: z.string().optional(),
  is_active: z.boolean(),
});

export type AgentFormValues = z.infer<typeof agentFormSchema>;

// ─── Prompt ───────────────────────────────────────────────────────────────────
// Поля формы: name, template_text (оба обязательны).

export const promptFormSchema = z.object({
  name: z.string().min(1, 'Название промпта обязательно').max(100),
  template_text: z.string().min(1, 'Текст промпта обязателен'),
});

export type PromptFormValues = z.infer<typeof promptFormSchema>;

// ─── Manager (сотрудник организации) ──────────────────────────────────────────
// Поля: full_name (обязательно), email (обязательно), telegram_username
// (необязательно, 5-32 символа: латиница/цифры/«_», первый символ — буква;
// ведущий «@» допускается). Правила совпадают с backend (schemas/manager.py).

const TELEGRAM_USERNAME_RE = /^@?[A-Za-z][A-Za-z0-9_]{4,31}$/;

const telegramUsernameField = z
  .string()
  .trim()
  .refine((v) => v === '' || TELEGRAM_USERNAME_RE.test(v), {
    message: 'Telegram username: 5–32 символа, латиница, цифры и «_», первый символ — буква',
  });

export const managerContactSchema = z.object({
  full_name: z.string().trim().min(1, 'Укажите имя менеджера').max(255),
  email: z
    .string()
    .trim()
    .min(1, 'Укажите email')
    .max(255)
    .pipe(z.email('Введите корректный email')),
  telegram_username: telegramUsernameField,
});

export type ManagerContactValues = z.infer<typeof managerContactSchema>;

export const managerEditSchema = z.object({
  full_name: z.string().trim().min(1, 'Укажите имя менеджера').max(255),
  telegram_username: telegramUsernameField,
});

export type ManagerEditValues = z.infer<typeof managerEditSchema>;

/** Пустой username превращаем в undefined, «@» в начале убираем. */
export function normalizeTelegramUsername(value: string): string | undefined {
  const normalized = value.trim().replace(/^@/, '');
  return normalized === '' ? undefined : normalized;
}

// ─── Organization ─────────────────────────────────────────────────────────────
// Поля: name, description (необязательно), status ('active' | 'archived'),
// а также первый Manager организации (имя, email, Telegram — необязательно).

export const organizationFormSchema = z.object({
  name: z.string().min(1, 'Название организации обязательно').max(255),
  description: z.string().max(1000).optional(),
  status: z.enum(['active', 'archived']),
  first_manager: managerContactSchema,
});

export type OrganizationFormValues = z.infer<typeof organizationFormSchema>;

// ─── Принятие приглашения ─────────────────────────────────────────────────────
// Минимум 10 символов — как на backend (PASSWORD_MIN_LENGTH).

export const acceptInviteSchema = z
  .object({
    password: z
      .string()
      .min(10, 'Пароль должен содержать минимум 10 символов')
      .max(128, 'Пароль не должен быть длиннее 128 символов')
      .refine((v) => v.trim() !== '', { message: 'Пароль не может состоять из пробелов' }),
    confirm: z.string(),
  })
  .refine((v) => v.password === v.confirm, {
    path: ['confirm'],
    message: 'Пароли не совпадают',
  });

export type AcceptInviteValues = z.infer<typeof acceptInviteSchema>;

// ─── Product ──────────────────────────────────────────────────────────────────
// Поля: sku (необязательно), name (обязательно), category (необязательно),
// unit (select с дефолтом 'шт.'), description (необязательно).
// ВАЖНО: у товара НЕТ цены — цена управляется отдельно через PriceModal.

export const productFormSchema = z.object({
  sku: z.string().max(100).optional(),
  name: z.string().min(1, 'Название товара обязательно').max(255),
  category: z.string().max(100).optional(),
  unit: z.string().max(50),
  description: z.string().max(1000).optional(),
});

export type ProductFormValues = z.infer<typeof productFormSchema>;

// ─── Service ──────────────────────────────────────────────────────────────────
// Поля: name (обязательно), category (необязательно),
// duration_minutes (необязательно, int32), description (необязательно).

export const serviceFormSchema = z.object({
  name: z.string().min(1, 'Название услуги обязательно').max(255),
  category: z.string().max(100).optional(),
  duration_minutes: z
    .number()
    .int()
    .nonnegative('Длительность не может быть отрицательной')
    .max(2147483647, 'Длительность не может превышать 2 147 483 647 минут')
    .optional(),
  description: z.string().max(1000).optional(),
});

export type ServiceFormValues = z.infer<typeof serviceFormSchema>;

// ─── Price ────────────────────────────────────────────────────────────────────
// Поля: type ('product' | 'service' — переключатель), selectedId (id товара
// или услуги), price (обязательно, >= 0), currency.

export const priceFormSchema = z.object({
  type: z.enum(['product', 'service']),
  selectedId: z.string().min(1, 'Выберите товар или услугу'),
  price: z
    .number()
    .nonnegative('Цена не может быть отрицательной')
    .max(9999999999.99, 'Цена не может превышать 9,999,999,999.99'),
  currency: z.string(),
});

export type PriceFormValues = z.infer<typeof priceFormSchema>;

// ─── Widget: Domain ───────────────────────────────────────────────────────────
// Поля: api_key_id (select, обязателен), domain_name (обязателен).

export const addDomainFormSchema = z.object({
  api_key_id: z.string().min(1, 'Выберите API-ключ'),
  domain_name: z.string().min(1, 'Введите домен').max(255),
});

export type AddDomainFormValues = z.infer<typeof addDomainFormSchema>;

// ─── Widget: API Key ──────────────────────────────────────────────────────────
// Поля: name (обязателен), agent_id (select, обязателен).

export const createKeyFormSchema = z.object({
  name: z.string().min(1, 'Введите название ключа').max(100),
  agent_id: z.string().min(1, 'Выберите агента'),
});

export type CreateKeyFormValues = z.infer<typeof createKeyFormSchema>;

// ─── API error helper ─────────────────────────────────────────────────────────

/**
 * Извлекает читаемый текст ошибки из выброшенного исключения.
 * apiClient уже парсит `detail` из JSON-ответа бэка и кладёт его в error.message,
 * поэтому достаточно вернуть message как есть — пользователь увидит реальный текст.
 */
export function extractApiErrorMessage(err: unknown, fallback = 'Что-то пошло не так'): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === 'string') return err;
  return fallback;
}
