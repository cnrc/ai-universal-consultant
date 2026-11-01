import type { FieldErrors, UseFormRegister } from 'react-hook-form';

const INPUT_CLASS =
  'w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-60';

interface ManagerFormFieldsValues {
  full_name: string;
  email?: string;
  telegram_username: string;
}

interface ManagerFormFieldsProps {
  // Общие поля есть у обеих форм; email — только при создании.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  register: UseFormRegister<any>;
  errors: FieldErrors<ManagerFormFieldsValues>;
  /** Префикс имён полей: 'first_manager.' внутри формы организации. */
  prefix?: string;
  idPrefix: string;
  withEmail?: boolean;
  autoFocus?: boolean;
}

function fieldError(errors: FieldErrors<ManagerFormFieldsValues>, key: keyof ManagerFormFieldsValues) {
  return errors[key]?.message as string | undefined;
}

export function ManagerFormFields({
  register,
  errors,
  prefix = '',
  idPrefix,
  withEmail = false,
  autoFocus = false,
}: ManagerFormFieldsProps) {
  return (
    <>
      <div className="space-y-2">
        <label htmlFor={`${idPrefix}-name`} className="text-sm font-medium">
          Имя менеджера
        </label>
        <input
          id={`${idPrefix}-name`}
          type="text"
          placeholder="Иван Петров"
          autoFocus={autoFocus}
          className={INPUT_CLASS}
          {...register(`${prefix}full_name`)}
        />
        {fieldError(errors, 'full_name') && (
          <p className="text-xs text-destructive">{fieldError(errors, 'full_name')}</p>
        )}
      </div>

      {withEmail && (
        <div className="space-y-2">
          <label htmlFor={`${idPrefix}-email`} className="text-sm font-medium">
            Email (логин)
          </label>
          <input
            id={`${idPrefix}-email`}
            type="email"
            autoComplete="off"
            placeholder="manager@company.com"
            className={INPUT_CLASS}
            {...register(`${prefix}email`)}
          />
          {fieldError(errors, 'email') && (
            <p className="text-xs text-destructive">{fieldError(errors, 'email')}</p>
          )}
        </div>
      )}

      <div className="space-y-2">
        <label htmlFor={`${idPrefix}-tg`} className="text-sm font-medium">
          Telegram username <span className="text-muted-foreground font-normal">(необязательно)</span>
        </label>
        <input
          id={`${idPrefix}-tg`}
          type="text"
          autoComplete="off"
          placeholder="@username"
          className={INPUT_CLASS}
          {...register(`${prefix}telegram_username`)}
        />
        {fieldError(errors, 'telegram_username') && (
          <p className="text-xs text-destructive">{fieldError(errors, 'telegram_username')}</p>
        )}
      </div>
    </>
  );
}
