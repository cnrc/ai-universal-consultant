import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { knowledgeApi, KnowledgeDocument } from "../api/knowledge-api";
import { KNOWLEDGE_QUERY_KEY } from "../api/query-keys";
import { useTenant } from "@/providers/TenantProvider";
import { useAuth } from "@/features/auth/hooks/use-auth";
import { useBackgroundTasks } from "@/features/tasks/providers/BackgroundTasksProvider";

export { KNOWLEDGE_QUERY_KEY };

/** Строка таблицы: документ сервера + поля, нужные только отображению. */
export interface Document extends KnowledgeDocument {
  file_size?: number;
  organization_id: string;
  organization_name: string;
}

export function useKnowledge() {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();
  const { pollNow } = useBackgroundTasks();

  // Список документов сам НЕ опрашивается по таймеру. Живой прогресс идёт из
  // единого опроса операций (BackgroundTasksProvider), а список
  // перезапрашивается один раз при завершении/появлении операции.
  const documentsQuery = useQuery({
    queryKey: [...KNOWLEDGE_QUERY_KEY, currentTenantId],
    queryFn: async ({ signal }): Promise<Document[]> => {
      const docs = await knowledgeApi.getDocuments(signal);
      return docs.map((doc) => ({
        ...doc,
        file_size: undefined,
        organization_id: doc.customer_id,
        organization_name: "Организация",
      }));
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const uploadDocument = useMutation({
    mutationFn: (file: File) => knowledgeApi.uploadDocument(file),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_QUERY_KEY });
      pollNow();
    },
  });

  const deleteDocument = useMutation({
    mutationFn: knowledgeApi.deleteDocument,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_QUERY_KEY });
      pollNow();
    },
  });

  const downloadDocument = useMutation({
    mutationFn: knowledgeApi.downloadDocument,
  });

  const searchDocuments = useMutation({
    mutationFn: knowledgeApi.search,
  });

  return {
    documents: documentsQuery.data || [],
    isLoading: documentsQuery.isLoading,
    isError: documentsQuery.isError,
    refetch: documentsQuery.refetch,
    uploadDocument,
    deleteDocument,
    downloadDocument,
    searchDocuments,
    isUploading: uploadDocument.isPending,
    isDeleting: deleteDocument.isPending,
    isDownloading: downloadDocument.isPending,
    isSearching: searchDocuments.isPending,
  };
}
