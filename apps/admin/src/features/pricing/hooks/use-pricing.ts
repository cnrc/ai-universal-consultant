import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { pricingApi, Product as ApiProduct, Service as ApiService, PriceItem as ApiPriceItem } from '../api/pricing-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useBackgroundTasks } from '@/features/tasks/providers/BackgroundTasksProvider';

export interface Product {
  id: string;
  sku: string;
  name: string;
  description: string;
  category: string;
  unit: string;
  organization_id: string;
  organization_name: string;
  created_at: string;
  updated_at: string;
}

export interface Service {
  id: string;
  name: string;
  description: string;
  category: string;
  duration_minutes: number;
  organization_id: string;
  organization_name: string;
  created_at: string;
  updated_at: string;
}

export interface PriceItem {
  id: string;
  product_id: string | null;
  service_id: string | null;
  price: number;
  currency: string;
  organization_id: string;
  organization_name: string;
  created_at: string;
  updated_at: string;
  product?: Product;
  service?: Service;
}

export interface PricingFilters {
  search?: string;
  category?: string;
  type?: 'all' | 'products' | 'services';
}

export const PRICING_QUERY_KEY = ['pricing'];

export function usePricing(filters?: PricingFilters) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();
  const { pollNow } = useBackgroundTasks();

  const search = filters?.search;
  const category = filters?.category;
  const type = filters?.type || 'all';

  const productsQuery = useQuery({
    queryKey: [...PRICING_QUERY_KEY, 'products', currentTenantId, search, category],
    queryFn: async ({ signal }) => {
      const params: { search?: string; category?: string } = {};
      if (search) params.search = search;
      if (category && category !== 'all') params.category = category;
      
      const data = await pricingApi.getProducts(params, signal);
      const orgName = 'Организация';
      
      return data.map((item: ApiProduct) => ({
        id: item.id,
        sku: item.sku || '',
        name: item.name,
        description: item.description || '',
        category: item.category || 'Без категории',
        unit: item.unit || 'шт.',
        organization_id: item.customer_id,
        organization_name: orgName,
        created_at: item.created_at,
        updated_at: item.updated_at,
      }));
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const servicesQuery = useQuery({
    queryKey: [...PRICING_QUERY_KEY, 'services', currentTenantId, search, category],
    queryFn: async ({ signal }) => {
      const params: { search?: string; category?: string } = {};
      if (search) params.search = search;
      if (category && category !== 'all') params.category = category;
      
      const data = await pricingApi.getServices(params, signal);
      const orgName = 'Организация';
      
      return data.map((item: ApiService) => ({
        id: item.id,
        name: item.name,
        description: item.description || '',
        category: item.category || 'Без категории',
        duration_minutes: item.duration_minutes || 0,
        organization_id: item.customer_id,
        organization_name: orgName,
        created_at: item.created_at,
        updated_at: item.updated_at,
      }));
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const pricesQuery = useQuery({
    queryKey: [...PRICING_QUERY_KEY, 'prices', currentTenantId],
    queryFn: async ({ signal }) => {
      const data = await pricingApi.getPrices(undefined, signal);
      const orgName = 'Организация';
      return data.map((item: ApiPriceItem) => ({
        id: item.id,
        product_id: item.product_id || null,
        service_id: item.service_id || null,
        price: item.price,
        currency: item.currency,
        organization_id: item.customer_id,
        organization_name: orgName,
        created_at: item.created_at,
        updated_at: item.updated_at,
      }));
    },
    enabled: !isAdmin || !!currentTenantId,
  });

  const allProducts = productsQuery.data || [];
  const allServices = servicesQuery.data || [];
  const allPrices = pricesQuery.data || [];

  const filteredProducts = type === 'all' || type === 'products' ? allProducts : [];
  const filteredServices = type === 'all' || type === 'services' ? allServices : [];

  const searchPrice = useMutation({
    mutationFn: pricingApi.searchPrice,
  });

  const createProduct = useMutation({
    mutationFn: pricingApi.createProduct,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'products'] });
    },
  });

  const updateProduct = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updateProduct>[1] }) =>
      pricingApi.updateProduct(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'products'] });
    },
  });

  const deleteProduct = useMutation({
    mutationFn: pricingApi.deleteProduct,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'products'] });
    },
  });

  const createService = useMutation({
    mutationFn: pricingApi.createService,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'services'] });
    },
  });

  const updateService = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updateService>[1] }) =>
      pricingApi.updateService(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'services'] });
    },
  });

  const deleteService = useMutation({
    mutationFn: pricingApi.deleteService,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'services'] });
    },
  });

  const createPrice = useMutation({
    mutationFn: pricingApi.createPrice,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'prices'] });
    },
  });

  const updatePrice = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updatePrice>[1] }) =>
      pricingApi.updatePrice(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'prices'] });
    },
  });

  const deletePrice = useMutation({
    mutationFn: pricingApi.deletePrice,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'prices'] });
    },
  });

  const importPrices = useMutation({
    mutationFn: pricingApi.importPrices,
    // Опрос центра задач остановлен, пока нет активных операций: после
    // запуска импорта будим его, чтобы новая задача, её прогресс и
    // завершение появились без ручного обновления страницы.
    onSuccess: () => {
      pollNow();
    },
  });

  const getImportStatus = useMutation({
    mutationFn: pricingApi.getImportStatus,
  });

  const whitelist = useQuery({
  queryKey: [...PRICING_QUERY_KEY, 'whitelist', currentTenantId],
  queryFn: ({ signal }) => pricingApi.getWhitelist(signal),
  enabled: !isAdmin || !!currentTenantId,
});

const addToWhitelist = useMutation({
  mutationFn: pricingApi.addToWhitelist,
  onSuccess: () => {
    queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'whitelist'] });
  },
});

const removeFromWhitelist = useMutation({
  mutationFn: pricingApi.removeFromWhitelist,
  onSuccess: () => {
    queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'whitelist'] });
  },
});

const refetchWhitelist = () => {
  queryClient.invalidateQueries({ queryKey: [...PRICING_QUERY_KEY, 'whitelist'] });
};

  const allCategories = [
    ...new Set([
      ...allProducts.map(p => p.category),
      ...allServices.map(s => s.category),
    ]),
  ].filter(Boolean);

  return {
    products: filteredProducts,
    services: filteredServices,
    prices: allPrices,
    allProducts,
    allServices,
    allCategories,
    isLoading: productsQuery.isLoading || servicesQuery.isLoading || pricesQuery.isLoading,
    isError: productsQuery.isError || servicesQuery.isError || pricesQuery.isError,
    refetch: () => {
      productsQuery.refetch();
      servicesQuery.refetch();
      pricesQuery.refetch();
    },

    searchPrice,
    createProduct,
    updateProduct,
    deleteProduct,
    createService,
    updateService,
    deleteService,
    createPrice,
    updatePrice,
    deletePrice,
    importPrices,
    getImportStatus,
    isCreatingProduct: createProduct.isPending,
    isCreatingService: createService.isPending,
    isCreatingPrice: createPrice.isPending,
    isImporting: importPrices.isPending,
    whitelist,
    addToWhitelist,
    removeFromWhitelist,
    refetchWhitelist,
  };
}