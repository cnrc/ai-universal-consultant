import type { KnowledgeDocument } from "../api/knowledge-api";

/**
 * Обновить документ в кэше списка ответом API, сохранив поля, которые
 * добавляет только клиент (organization_id, organization_name, file_size
 * в useKnowledge). Полная замена объекта теряла бы их: например, пропадала
 * кнопка «Скачать», которая зависит от organization_id.
 */
export function mergeUpdatedDocument<T extends KnowledgeDocument>(
  list: T[] | undefined,
  updated: KnowledgeDocument,
): T[] | undefined {
  return list?.map((doc) => (doc.id === updated.id ? { ...doc, ...updated } : doc));
}
