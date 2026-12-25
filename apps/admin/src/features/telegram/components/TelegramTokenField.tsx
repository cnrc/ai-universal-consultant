'use client';

import { useEffect, type RefObject } from 'react';
import { Eye, EyeOff } from 'lucide-react';

interface TelegramTokenFieldProps {
  showToken: boolean;
  disabled: boolean;
  clearNonce: number;
  inputRef: RefObject<HTMLInputElement | null>;
  onChange: (value: string) => void;
  onToggleVisibility: () => void;
}

/**
 * Поле Bot Token.
 *
 * Всегда type="password" по умолчанию (без CSS-маскировки), с явным
 * переключателем видимости. Uncontrolled: значение не дублируется в React
 * state/query-кэше; при clearNonce DOM-значение очищается.
 */
export function TelegramTokenField({
  showToken,
  disabled,
  clearNonce,
  inputRef,
  onChange,
  onToggleVisibility,
}: TelegramTokenFieldProps) {
  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.value = '';
    }
  }, [clearNonce, inputRef]);

  return (
    <div className="space-y-2">
      <label htmlFor="telegram-bot-token" className="text-sm font-medium">
        Bot Token
      </label>
      <div className="flex gap-2">
        <input
          ref={inputRef}
          id="telegram-bot-token"
          name="telegram-bot-token"
          type={showToken ? 'text' : 'password'}
          defaultValue=""
          onChange={(e) => onChange(e.target.value)}
          disabled={disabled}
          autoComplete="new-password"
          autoCorrect="off"
          autoCapitalize="off"
          spellCheck={false}
          data-lpignore="true"
          data-1p-ignore="true"
          data-bwignore="true"
          data-form-type="other"
          placeholder="123456789:AA…"
          className="flex-1 px-3 py-2 border rounded-lg text-sm bg-background font-mono focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50"
        />
        <button
          type="button"
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          onClick={onToggleVisibility}
          disabled={disabled}
          aria-label={showToken ? 'Скрыть токен' : 'Показать токен'}
          aria-pressed={showToken}
        >
          {showToken ? (
            <EyeOff className="w-4 h-4" />
          ) : (
            <Eye className="w-4 h-4" />
          )}
        </button>
      </div>
    </div>
  );
}
