/**
 * Форматы, которые база знаний реально обрабатывает.
 * Должны совпадать с KNOWLEDGE_ALLOWED_EXTENSIONS и экстракторами бэкенда
 * (app/tasks/extractor.py). Excel/CSV относятся к импорту прайса, а не
 * к базе знаний.
 */
export const SUPPORTED_EXTENSIONS = ['.pdf', '.docx', '.txt'] as const;

/** Совпадает с KNOWLEDGE_MAX_FILE_SIZE на бэкенде (10 МБ). */
export const MAX_FILE_SIZE_MB = 10;

export const ACCEPT_ATTRIBUTE = SUPPORTED_EXTENSIONS.join(',');
export const FORMATS_LABEL = SUPPORTED_EXTENSIONS.map((e) => e.slice(1).toUpperCase()).join(', ');

export type RejectReason = 'type' | 'size';

export interface RejectedFile {
  file: File;
  reason: RejectReason;
}

function extensionOf(name: string): string {
  const i = name.lastIndexOf('.');
  return i === -1 ? '' : name.slice(i).toLowerCase();
}

/** Разделить файлы на допустимые и отклонённые (drag&drop обходит атрибут accept). */
export function splitSupportedFiles(files: File[]): {
  accepted: File[];
  rejected: RejectedFile[];
} {
  const accepted: File[] = [];
  const rejected: RejectedFile[] = [];
  for (const file of files) {
    if (!(SUPPORTED_EXTENSIONS as readonly string[]).includes(extensionOf(file.name))) {
      rejected.push({ file, reason: 'type' });
    } else if (file.size > MAX_FILE_SIZE_MB * 1024 * 1024) {
      rejected.push({ file, reason: 'size' });
    } else {
      accepted.push(file);
    }
  }
  return { accepted, rejected };
}

export function describeRejected(rejected: RejectedFile[]): string {
  const byType = rejected.filter((r) => r.reason === 'type').map((r) => r.file.name);
  const bySize = rejected.filter((r) => r.reason === 'size').map((r) => r.file.name);
  const parts: string[] = [];
  if (byType.length) {
    parts.push(`Формат не поддерживается: ${byType.join(', ')}. Допустимы: ${FORMATS_LABEL}.`);
  }
  if (bySize.length) {
    parts.push(`Больше ${MAX_FILE_SIZE_MB} МБ: ${bySize.join(', ')}.`);
  }
  return parts.join(' ');
}
