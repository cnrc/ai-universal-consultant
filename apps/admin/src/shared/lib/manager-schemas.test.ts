import { describe, it, expect } from 'vitest';
import {
  acceptInviteSchema,
  managerContactSchema,
  managerEditSchema,
  normalizeTelegramUsername,
  organizationFormSchema,
} from './schemas';

describe('managerContactSchema', () => {
  const valid = { full_name: 'Иван Петров', email: 'ivan@acme.io', telegram_username: '' };

  it('принимает имя и email, Telegram необязателен', () => {
    expect(managerContactSchema.safeParse(valid).success).toBe(true);
  });

  it('принимает username с ведущим @', () => {
    expect(managerContactSchema.safeParse({ ...valid, telegram_username: '@ivan_p1' }).success).toBe(true);
  });

  it.each([
    ['пустое имя', { ...valid, full_name: '   ' }],
    ['некорректный email', { ...valid, email: 'not-an-email' }],
    ['слишком короткий username', { ...valid, telegram_username: 'abc' }],
    ['username начинается с цифры', { ...valid, telegram_username: '1abcde' }],
    ['username с пробелом', { ...valid, telegram_username: 'a bcde' }],
  ])('отклоняет: %s', (_name, value) => {
    expect(managerContactSchema.safeParse(value).success).toBe(false);
  });
});

describe('managerEditSchema', () => {
  it('email в форме редактирования не участвует', () => {
    expect(managerEditSchema.safeParse({ full_name: 'Мария', telegram_username: '' }).success).toBe(true);
  });
});

describe('normalizeTelegramUsername', () => {
  it('убирает @ и превращает пустое значение в undefined', () => {
    expect(normalizeTelegramUsername('@ivan_p1')).toBe('ivan_p1');
    expect(normalizeTelegramUsername('  ')).toBeUndefined();
    expect(normalizeTelegramUsername('@')).toBeUndefined();
  });
});

describe('organizationFormSchema', () => {
  it('требует первого менеджера', () => {
    const base = { name: 'Ромашка', status: 'active' as const };
    expect(organizationFormSchema.safeParse(base).success).toBe(false);
    expect(
      organizationFormSchema.safeParse({
        ...base,
        first_manager: { full_name: 'Иван', email: 'ivan@acme.io', telegram_username: '' },
      }).success
    ).toBe(true);
  });
});

describe('acceptInviteSchema', () => {
  it('принимает совпадающие пароли от 10 символов', () => {
    expect(
      acceptInviteSchema.safeParse({ password: 'correct-horse', confirm: 'correct-horse' }).success
    ).toBe(true);
  });

  it.each([
    ['короткий пароль', { password: 'short', confirm: 'short' }],
    ['пароли не совпадают', { password: 'correct-horse', confirm: 'correct-house' }],
    ['пароль из пробелов', { password: ' '.repeat(12), confirm: ' '.repeat(12) }],
  ])('отклоняет: %s', (_name, value) => {
    expect(acceptInviteSchema.safeParse(value).success).toBe(false);
  });
});
