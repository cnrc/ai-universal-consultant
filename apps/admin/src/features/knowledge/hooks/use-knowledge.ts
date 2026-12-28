import { useMemo } from "react";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { knowledgeApi, KnowledgeDocument } from "../api/knowledge-api";
import { KNOWLEDGE_QUERY_KEY } from "../api/query-keys";
import { useTenant } from "@/providers/TenantProvider";
import { useAuth } from "@/features/auth/hooks/use-auth";
import { useBackgroundTasks } from "@/features/tasks/providers/BackgroundTasksProvider";
import { queryKeys } from "@/shared/lib/query-keys";

export { KNOWLEDGE_QUERY_KEY };

export const KNOWLEDGE_PAGE_SIZE = 50;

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
  // Грузим страницами по 50: большие реестры не тянутся целиком.
  const documentsQuery = useInfiniteQuery({
    queryKey: queryKeys.knowledge.documents(currentTenantId),
    queryFn: async ({ pageParam, signal }): Promise<Document[]> => {
      const docs = await knowledgeApi.getDocuments(
        { skip: pageParam, limit: KNOWLEDGE_PAGE_SIZE },
        signal,
      );
      return docs.map((doc) => ({
        ...doc,
        file_size: undefined,
        organization_id: doc.customer_id,
        organization_name: "Организация",
      }));
    },
    initialPageParam: 0,
    getNextPageParam: (lastPage, allPages) => {
      if (lastPage.length < KNOWLEDGE_PAGE_SIZE) return undefined;
      return allPages.reduce((sum, page) => sum + page.length, 0);
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const documents = useMemo(
    () => documentsQuery.data?.pages.flat() ?? [],
    [documentsQuery.data],
  );

  const invalidateDocuments = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.knowledge.documentsRoot });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const uploadDocument = useMutation({
    mutationFn: (file: File) => knowledgeApi.uploadDocument(file),
    onSuccess: () => {
      invalidateDocuments();
      pollNow();
    },
  });

  const deleteDocument = useMutation({
    mutationFn: knowledgeApi.deleteDocument,
    onSuccess: () => {
      invalidateDocuments();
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
    documents,
    isLoading: documentsQuery.isLoading,
    isError: documentsQuery.isError,
    refetch: documentsQuery.refetch,
    hasNextPage: documentsQuery.hasNextPage,
    fetchNextPage: documentsQuery.fetchNextPage,
    isFetchingNextPage: documentsQuery.isFetchingNextPage,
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
