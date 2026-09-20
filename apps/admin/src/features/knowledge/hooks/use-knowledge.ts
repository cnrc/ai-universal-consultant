import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  knowledgeApi,
  KnowledgeDocument,
  DocumentStatus,
} from "../api/knowledge-api";
import { useTenant } from "@/providers/TenantProvider";
import { useAuth } from "@/features/auth/hooks/use-auth";

const PROCESSING_STATUSES = new Set<DocumentStatus>([
  "uploaded",
  "parsing",
  "parsed",
  "chunking",
  "chunked",
  "embedding",
  "embedded",
  "indexing",
]);

export interface Document {
  id: string;
  file_name: string;
  status: DocumentStatus;
  file_size?: number;
  source_url?: string;
  organization_id: string;
  organization_name: string;
  created_at: string;
  updated_at: string;
}

export const KNOWLEDGE_QUERY_KEY = ["knowledge"];

export function useKnowledge() {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const documentsQuery = useQuery({
    queryKey: [...KNOWLEDGE_QUERY_KEY, currentTenantId],
    queryFn: async ({ signal }) => {
      const docs = await knowledgeApi.getDocuments(signal);

      const orgName = "Организация";

      return docs.map((doc: KnowledgeDocument) => ({
        id: doc.id,
        file_name: doc.file_name,
        status: doc.status,
        file_size: undefined,
        source_url: doc.source_url,
        organization_id: doc.customer_id,
        organization_name: orgName,
        created_at: doc.created_at,
        updated_at: doc.updated_at,
      }));
    },
    enabled: !isAdmin || !!currentTenantId,
    refetchInterval: (query) => {
      const data = query.state.data as Document[] | undefined;
      const hasPending = data?.some((doc) =>
        PROCESSING_STATUSES.has(doc.status),
      );
      return hasPending ? 3000 : false;
    },
  });

  const uploadDocument = useMutation({
    mutationFn: (file: File) => knowledgeApi.uploadDocument(file),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_QUERY_KEY });
    },
  });

  const deleteDocument = useMutation({
    mutationFn: knowledgeApi.deleteDocument,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: KNOWLEDGE_QUERY_KEY });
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
