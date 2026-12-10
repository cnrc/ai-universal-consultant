import type { PriceImportRowError, PriceImportStatus } from '../api/pricing-api';

/** Колонки шаблона прайса (первая строка файла). */
export const IMPORT_TEMPLATE_COLUMNS = [
  'type',
  'sku',
  'name',
  'description',
  'category',
  'unit',
  'duration_minutes',
  'price',
  'currency',
] as const;

export const IMPORT_ACCEPTED_EXTENSION = '.xlsx';

/**
 * Совпадает с серверным лимитом по умолчанию. Это лишь быстрая проверка до
 * отправки — окончательное решение всегда за сервером.
 */
export const IMPORT_MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024;

/** Текст ошибки для файла, который не стоит даже отправлять; null — файл ок. */
export function validateImportFile(file: { name: string; size: number }): string | null {
  const lower = file.name.toLowerCase();
  if (lower.endsWith('.xls')) {
    return 'Формат .xls не поддерживается. Сохраните файл как .xlsx.';
  }
  if (!lower.endsWith(IMPORT_ACCEPTED_EXTENSION)) {
    return 'Допустим только формат .xlsx.';
  }
  if (file.size === 0) {
    return 'Файл пуст.';
  }
  if (file.size > IMPORT_MAX_FILE_SIZE_BYTES) {
    return `Файл слишком большой. Максимальный размер: ${IMPORT_MAX_FILE_SIZE_BYTES / (1024 * 1024)} МБ.`;
  }
  return null;
}

/** «Строка 3, колонка price: …» — номер строки как в Excel. */
export function formatRowError(error: PriceImportRowError): string {
  const where = error.column
    ? `Строка ${error.row}, колонка ${error.column}`
    : `Строка ${error.row}`;
  return `${where}: ${error.message}`;
}

export type ImportTaskStatus = PriceImportStatus['status'];

export function isTerminalImportStatus(status: ImportTaskStatus): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}

const created = (result: Record<string, unknown> | null | undefined, key: string): number | null => {
  const value = result?.[key];
  return typeof value === 'number' ? value : null;
};

/** Итог завершённого импорта для показа пользователю. */
export function summarizeImportResult(
  result: Record<string, unknown> | null | undefined,
): string | null {
  const total = created(result, 'total');
  const createdRows = created(result, 'created');
  const updatedRows = created(result, 'updated');
  if (total === null || createdRows === null || updatedRows === null) return null;
  return `Обработано строк: ${total}. Создано: ${createdRows}, обновлено: ${updatedRows}.`;
}
