import { createElement, createRef } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { TelegramTokenField } from '../components/TelegramTokenField';

describe('TelegramTokenField', () => {
  it('по умолчанию рендерит input type=password без CSS-маскировки и с кнопкой показа', () => {
    const html = renderToStaticMarkup(
      createElement(TelegramTokenField, {
        showToken: false,
        disabled: false,
        clearNonce: 0,
        inputRef: createRef<HTMLInputElement>(),
        onChange: vi.fn(),
        onToggleVisibility: vi.fn(),
      })
    );
    expect(html).toContain('type="password"');
    expect(html).not.toContain('type="text"');
    expect(html).not.toContain('-webkit-text-security');
    expect(html).toContain('aria-label="Показать токен"');
    expect(html).toContain('aria-pressed="false"');
    expect(html).toMatch(/autocomplete="new-password"/i);
  });

  it('переключатель видимости меняет type на text и aria-label', () => {
    const html = renderToStaticMarkup(
      createElement(TelegramTokenField, {
        showToken: true,
        disabled: false,
        clearNonce: 0,
        inputRef: createRef<HTMLInputElement>(),
        onChange: vi.fn(),
        onToggleVisibility: vi.fn(),
      })
    );
    expect(html).toContain('type="text"');
    expect(html).toContain('aria-label="Скрыть токен"');
    expect(html).toContain('aria-pressed="true"');
  });

  it('во время запроса поле и переключатель disabled', () => {
    const html = renderToStaticMarkup(
      createElement(TelegramTokenField, {
        showToken: false,
        disabled: true,
        clearNonce: 0,
        inputRef: createRef<HTMLInputElement>(),
        onChange: vi.fn(),
        onToggleVisibility: vi.fn(),
      })
    );
    expect(html).toMatch(/<input[^>]*disabled/);
    expect(html).toMatch(/<button[^>]*disabled/);
  });
});
