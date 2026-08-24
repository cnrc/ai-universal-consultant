'use client';

import { Icon } from './Icons';

interface DataStateProps {
  isLoading: boolean;
  isError?: boolean;
  onRetry?: () => void;
  loadingLabel?: string;
  errorLabel?: string;
  minHeight?: string;
}

/**
 * Локальный индикатор загрузки/ошибки для области с данными (таблица,
 * список, блок статистики) — НЕ для всей страницы. Заголовок, фильтры,
 * кнопки действий и прочий "скелет" страницы должны рендериться сразу,
 * а этот компонент занимает место только внутри блока, зависящего от
 * запроса, который сейчас выполняется.
 *
 * При ошибке даёт пользователю понятное сообщение и кнопку "Повторить",
 * а не бесконечный спиннер без выхода.
 */
export function DataState({
  isLoading,
  isError,
  onRetry,
  loadingLabel = 'Загрузка…',
  errorLabel = 'Не удалось загрузить данные',
  minHeight = 'min-h-[200px]',
}: DataStateProps) {
  if (isError) {
    return (
      <div className={`flex flex-col items-center justify-center ${minHeight} text-center gap-3 border rounded-lg`}>
        <Icon name="AlertCircle" size={28} className="text-destructive" />
        <p className="text-muted-foreground text-sm">{errorLabel}</p>
        {onRetry && (
          <button
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg border hover:bg-muted transition-colors"
          >
            <Icon name="RefreshCw" size={14} />
            Повторить
          </button>
        )}
      </div>
    );
  }

  if (isLoading) {
    return (
      <div className={`flex items-center justify-center ${minHeight}`}>
        <div className="flex items-center gap-2 text-muted-foreground text-sm">
          <Icon name="Loader2" size={18} className="animate-spin" />
          {loadingLabel}
        </div>
      </div>
    );
  }

  return null;
}
