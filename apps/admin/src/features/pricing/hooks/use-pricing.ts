import { useMemo, useCallback } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { pricingApi, Product as ApiProduct, Service as ApiService, PriceItem as ApiPriceItem } from '../api/pricing-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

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
  activeTab?: 'products' | 'services' | 'prices' | 'import' | 'lookup';
  isPriceModalOpen?: boolean;
}

export const PRICING_QUERY_KEY = queryKeys.pricing.all;

export function usePricing(filters?: PricingFilters) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();

  const search = filters?.search;
  const category = filters?.category;
  const type = filters?.type || 'all';
  const activeTab = filters?.activeTab;
  const isPriceModalOpen = filters?.isPriceModalOpen;

  const isProductsNeeded = !activeTab || activeTab === 'products' || activeTab === 'prices' || !!isPriceModalOpen;
  const productsQuery = useQuery({
    queryKey: queryKeys.pricing.products(currentTenantId, { search, category }),
    queryFn: async ({ signal }) => {
      const params: { search?: string; category?: string } = {};
      if (search) params.search = search;
      if (category && category !== 'all') params.category = category;
      
      const data = await pricingApi.getProducts(params, signal);
      return data;
    },
    enabled: (!isAdmin || !!currentTenantId) && isProductsNeeded,
    staleTime: STALE_TIMES.PRICING,
  });

  const isServicesNeeded = !activeTab || activeTab === 'services' || activeTab === 'prices' || !!isPriceModalOpen;
  const servicesQuery = useQuery({
    queryKey: queryKeys.pricing.services(currentTenantId, { search, category }),
    queryFn: async ({ signal }) => {
      const params: { search?: string; category?: string } = {};
      if (search) params.search = search;
      if (category && category !== 'all') params.category = category;
      
      const data = await pricingApi.getServices(params, signal);
      return data;
    },
    enabled: (!isAdmin || !!currentTenantId) && isServicesNeeded,
    staleTime: STALE_TIMES.PRICING,
  });

  const isPricesNeeded = !activeTab || activeTab === 'prices';
  const pricesQuery = useQuery({
    queryKey: queryKeys.pricing.prices(currentTenantId),
    queryFn: async ({ signal }) => {
      const data = await pricingApi.getPrices(undefined, signal);
      return data;
    },
    enabled: (!isAdmin || !!currentTenantId) && isPricesNeeded,
    staleTime: STALE_TIMES.PRICING,
  });

  const allProducts: Product[] = useMemo(() => {
    const data = productsQuery.data || [];
    return data.map((item: ApiProduct) => ({
      id: item.id,
      sku: item.sku || '',
      name: item.name,
      description: item.description || '',
      category: item.category || 'Без категории',
      unit: item.unit || 'шт.',
      organization_id: item.customer_id,
      organization_name: 'Организация',
      created_at: item.created_at,
      updated_at: item.updated_at,
    }));
  }, [productsQuery.data]);

  const allServices: Service[] = useMemo(() => {
    const data = servicesQuery.data || [];
    return data.map((item: ApiService) => ({
      id: item.id,
      name: item.name,
      description: item.description || '',
      category: item.category || 'Без категории',
      duration_minutes: item.duration_minutes || 0,
      organization_id: item.customer_id,
      organization_name: 'Организация',
      created_at: item.created_at,
      updated_at: item.updated_at,
    }));
  }, [servicesQuery.data]);

  const allPrices: PriceItem[] = useMemo(() => {
    const data = pricesQuery.data || [];
    return data.map((item: ApiPriceItem) => ({
      id: item.id,
      product_id: item.product_id || null,
      service_id: item.service_id || null,
      price: item.price,
      currency: item.currency,
      organization_id: item.customer_id,
      organization_name: 'Организация',
      created_at: item.created_at,
      updated_at: item.updated_at,
    }));
  }, [pricesQuery.data]);

  const filteredProducts = useMemo(
    () => (type === 'all' || type === 'products' ? allProducts : []),
    [type, allProducts]
  );
  const filteredServices = useMemo(
    () => (type === 'all' || type === 'services' ? allServices : []),
    [type, allServices]
  );

  const searchPrice = useMutation({
    mutationFn: pricingApi.searchPrice,
  });

  const createProduct = useMutation({
    mutationFn: pricingApi.createProduct,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...queryKeys.pricing.all, 'products'] });
    },
  });

  const updateProduct = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updateProduct>[1] }) =>
      pricingApi.updateProduct(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...queryKeys.pricing.all, 'products'] });
    },
  });

  const deleteProduct = useMutation({
    mutationFn: pricingApi.deleteProduct,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...queryKeys.pricing.all, 'products'] });
    },
  });

  const createService = useMutation({
    mutationFn: pricingApi.createService,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...queryKeys.pricing.all, 'services'] });
    },
  });

  const updateService = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updateService>[1] }) =>
      pricingApi.updateService(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...queryKeys.pricing.all, 'services'] });
    },
  });

  const deleteService = useMutation({
    mutationFn: pricingApi.deleteService,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...queryKeys.pricing.all, 'services'] });
    },
  });

  const createPrice = useMutation({
    mutationFn: pricingApi.createPrice,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.prices(currentTenantId) });
    },
  });

  const updatePrice = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updatePrice>[1] }) =>
      pricingApi.updatePrice(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.prices(currentTenantId) });
    },
  });

  const deletePrice = useMutation({
    mutationFn: pricingApi.deletePrice,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.prices(currentTenantId) });
    },
  });

  const importPrices = useMutation({
    mutationFn: pricingApi.importPrices,
  });

  const getImportStatus = useMutation({
    mutationFn: pricingApi.getImportStatus,
  });

  const whitelist = useQuery({
    queryKey: queryKeys.pricing.whitelist(currentTenantId),
    queryFn: ({ signal }) => pricingApi.getWhitelist(signal),
    enabled: (!isAdmin || !!currentTenantId) && activeTab === 'lookup',
    staleTime: STALE_TIMES.PRICING,
  });

  const addToWhitelist = useMutation({
    mutationFn: pricingApi.addToWhitelist,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.whitelist(currentTenantId) });
    },
  });

  const removeFromWhitelist = useMutation({
    mutationFn: pricingApi.removeFromWhitelist,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.whitelist(currentTenantId) });
    },
  });

  const refetchWhitelist = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.whitelist(currentTenantId) });
  }, [queryClient, currentTenantId]);

  const allCategories = useMemo(
    () =>
      [
        ...new Set([
          ...allProducts.map((p) => p.category),
          ...allServices.map((s) => s.category),
        ]),
      ].filter(Boolean),
    [allProducts, allServices]
  );

  const isTabLoading = useMemo(() => {
    if (activeTab === 'products') return productsQuery.isLoading;
    if (activeTab === 'services') return servicesQuery.isLoading;
    if (activeTab === 'prices') return pricesQuery.isLoading || productsQuery.isLoading || servicesQuery.isLoading;
    if (activeTab === 'lookup') return whitelist.isLoading;
    return false;
  }, [activeTab, productsQuery.isLoading, servicesQuery.isLoading, pricesQuery.isLoading, whitelist.isLoading]);

  const isTabError = useMemo(() => {
    if (activeTab === 'products') return productsQuery.isError;
    if (activeTab === 'services') return servicesQuery.isError;
    if (activeTab === 'prices') return pricesQuery.isError;
    if (activeTab === 'lookup') return whitelist.isError;
    return false;
  }, [activeTab, productsQuery.isError, servicesQuery.isError, pricesQuery.isError, whitelist.isError]);

  const refetch = useCallback(() => {
    if (activeTab === 'products') productsQuery.refetch();
    else if (activeTab === 'services') servicesQuery.refetch();
    else if (activeTab === 'prices') {
      productsQuery.refetch();
      servicesQuery.refetch();
      pricesQuery.refetch();
    } else if (activeTab === 'lookup') {
      whitelist.refetch();
    }
  }, [activeTab, productsQuery, servicesQuery, pricesQuery, whitelist]);

  return {
    products: filteredProducts,
    services: filteredServices,
    prices: allPrices,
    allProducts,
    allServices,
    allCategories,
    isLoading: productsQuery.isLoading || servicesQuery.isLoading || pricesQuery.isLoading,
    isTabLoading,
    isTabError,
    isError: productsQuery.isError || servicesQuery.isError || pricesQuery.isError,
    refetch,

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