import { describe, it, expect } from 'vitest';
import {
  formatRowError,
  isTerminalImportStatus,
  summarizeImportResult,
  validateImportFile,
  IMPORT_MAX_FILE_SIZE_BYTES,
} from './import-flow';

describe('validateImportFile', () => {
  it('принимает .xlsx в любом регистре', () => {
    expect(validateImportFile({ name: 'price.xlsx', size: 10 })).toBeNull();
    expect(validateImportFile({ name: 'PRICE.XLSX', size: 10 })).toBeNull();
  });

  it('отклоняет .xls с подсказкой, а остальное — по формату', () => {
    expect(validateImportFile({ name: 'a.xls', size: 10 })).toMatch(/xls не поддерживается/);
    expect(validateImportFile({ name: 'a.csv', size: 10 })).toMatch(/только формат \.xlsx/);
    expect(validateImportFile({ name: 'a.xlsm', size: 10 })).toMatch(/только формат \.xlsx/);
  });

  it('отклоняет пустой и слишком большой файл', () => {
    expect(validateImportFile({ name: 'a.xlsx', size: 0 })).toMatch(/пуст/);
    expect(validateImportFile({ name: 'a.xlsx', size: IMPORT_MAX_FILE_SIZE_BYTES + 1 })).toMatch(/слишком большой/);
  });
});

describe('formatRowError', () => {
  it('указывает строку и колонку', () => {
    expect(
      formatRowError({ row: 3, column: 'price', code: 'invalid_price', message: 'Цена «abc» не является числом.' }),
    ).toBe('Строка 3, колонка price: Цена «abc» не является числом.');
  });

  it('работает без колонки', () => {
    expect(formatRowError({ row: 7, column: null, code: 'invalid_file', message: 'Плохо.' })).toBe('Строка 7: Плохо.');
  });
});

describe('статусы и итог', () => {
  it('определяет терминальные статусы', () => {
    expect(['completed', 'failed', 'cancelled'].every((s) => isTerminalImportStatus(s as never))).toBe(true);
    expect(isTerminalImportStatus('pending')).toBe(false);
    expect(isTerminalImportStatus('processing')).toBe(false);
  });

  it('формирует сводку результата и молчит при неполных данных', () => {
    expect(summarizeImportResult({ total: 5, created: 3, updated: 2 })).toBe(
      'Обработано строк: 5. Создано: 3, обновлено: 2.',
    );
    expect(summarizeImportResult({ total: 5 })).toBeNull();
    expect(summarizeImportResult(null)).toBeNull();
  });
});
