import type {
  DocumentAction,
  DocumentStage,
  KnowledgeDocument,
} from "../api/knowledge-api";
import type { OperationItem } from "@/features/tasks/api/tasks-api";

/** Этапы в порядке прохождения (failed — не этап, а исход). */
export const STAGE_ORDER: DocumentStage[] = [
  "uploaded",
  "parsing",
  "chunking",
  "embedding",
  "indexing",
  "ready",
];

export const STAGE_LABELS: Record<DocumentStage, string> = {
  uploaded: "Загружен",
  parsing: "Парсинг",
  chunking: "Чанкинг",
  embedding: "Векторизация",
  indexing: "Индексация",
  ready: "Готов",
  failed: "Ошибка",
};

export const ACTION_LABELS: Record<DocumentAction, string> = {
  retry: "Повторить",
  reparse: "Перепарсить",
  revectorize: "Перевекторизовать",
  delete: "Удалить",
  view_content: "Извлечённое содержимое",
};

export function formatChunkProgress(
  current: number | null | undefined,
  total: number | null | undefined,
): string | null {
  if (total == null || total <= 0) return null;
  const done = Math.max(0, Math.min(current ?? 0, total));
  return `${done} / ${total} chunks`;
}

export interface RowState {
  stage: DocumentStage;
  isActive: boolean;
  percent: number;
  current: number | null;
  total: number | null;
  failedStage: DocumentStage | null;
  errorMessage: string | null;
  actions: DocumentAction[];
}

function docState(doc: KnowledgeDocument): RowState {
  const hasChunks = doc.chunk_count > 0;
  const ready = doc.stage === "ready";
  return {
    stage: doc.stage,
    isActive: doc.stage !== "ready" && doc.stage !== "failed",
    percent: doc.progress_percent,
    // У готового документа векторизованы все фрагменты: счётчик прогона
    // (embedded_chunk_count) может быть 0, если векторизация была пропущена.
    current: hasChunks ? (ready ? doc.chunk_count : doc.embedded_chunk_count) : null,
    total: hasChunks ? doc.chunk_count : null,
    failedStage: doc.failed_stage ?? null,
    errorMessage: doc.error_message ?? null,
    actions: doc.available_actions,
  };
}

/**
 * Состояние строки таблицы. Источник истины — сервер: список документов
 * и обзор операций. Если обзор свежее списка (его updated_at новее), берём
 * этап и прогресс из него, чтобы не перезапрашивать весь список на каждом
 * шаге. Пока список не обновился, разрешено только удаление — остальные
 * действия посчитаны для устаревшего состояния.
 */
export function resolveRowState(
  doc: KnowledgeDocument,
  op?: OperationItem,
): RowState {
  const base = docState(doc);
  if (!op || !op.updated_at) return base;
  if (new Date(op.updated_at).getTime() <= new Date(doc.updated_at).getTime()) {
    return base;
  }

  const stage = (op.stage ?? doc.stage) as DocumentStage;
  const opFailed = op.status === "failed";
  const opDone = op.status === "completed";
  const resolvedStage: DocumentStage = opDone ? "ready" : opFailed ? "failed" : stage;

  return {
    stage: resolvedStage,
    isActive: !opDone && !opFailed,
    percent: op.progress_percent,
    current: op.progress_current ?? null,
    total: op.progress_total ?? null,
    failedStage: opFailed ? stage : null,
    errorMessage: op.error_message ?? null,
    actions: resolvedStage === doc.stage ? doc.available_actions : ["delete"],
  };
}
