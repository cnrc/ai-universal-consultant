import { useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { knowledgeApi, KnowledgeDocument } from '../api/knowledge-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

export interface Document {
  id: string;
  file_name: string;
  status: 'pending' | 'processing' | 'ready' | 'error';
  file_size?: number;
  source_url?: string;
  organization_id: string;
  organization_name: string;
  created_at: string;
  updated_at: string;
}

export const KNOWLEDGE_QUERY_KEY = queryKeys.knowledge.all;

export function useKnowledge() {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const documentsQuery = useQuery({
    queryKey: queryKeys.knowledge.documents(currentTenantId),
    queryFn: async ({ signal }) => {
      const docs = await knowledgeApi.getDocuments(signal);
      return docs;
    },
    enabled: !isAdmin || !!currentTenantId,
    staleTime: STALE_TIMES.KNOWLEDGE,
    refetchInterval: (query) => {
      const data = query.state.data as KnowledgeDocument[] | undefined;
      const hasPending = data?.some(
        (doc) => doc.status === 'pending' || doc.status === 'processing'
      );
      return hasPending ? 3000 : false;
    },
  });

  const documents: Document[] = useMemo(() => {
    const docs = documentsQuery.data || [];
    return docs.map((doc: KnowledgeDocument) => ({
      id: doc.id,
      file_name: doc.file_name,
      status: doc.status,
      file_size: undefined,
      source_url: doc.source_url,
      organization_id: doc.customer_id,
      organization_name: 'Организация',
      created_at: doc.created_at,
      updated_at: doc.updated_at,
    }));
  }, [documentsQuery.data]);

  const uploadDocument = useMutation({
    mutationFn: (file: File) => knowledgeApi.uploadDocument(file),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.knowledge.all });
    },
  });

  const deleteDocument = useMutation({
    mutationFn: knowledgeApi.deleteDocument,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.knowledge.all });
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