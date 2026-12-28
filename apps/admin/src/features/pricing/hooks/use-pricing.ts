import { useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { pricingApi, Product as ApiProduct, Service as ApiService, PriceItem as ApiPriceItem } from '../api/pricing-api';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useBackgroundTasks } from '@/features/tasks/providers/BackgroundTasksProvider';
import { queryKeys } from '@/shared/lib/query-keys';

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

export interface PricingQueryOptions {
  /** Какие каталоги реально нужны текущей вкладке. */
  products?: boolean;
  services?: boolean;
  prices?: boolean;
  whitelist?: boolean;
}

export const PRICING_QUERY_KEY = queryKeys.pricing.root;

export function usePricing(
  filters?: PricingFilters,
  options: PricingQueryOptions = {},
) {
  const {
    products: productsEnabled = true,
    services: servicesEnabled = true,
    prices: pricesEnabled = true,
    whitelist: whitelistEnabled = true,
  } = options;

  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const { isAdmin } = useAuth();
  const { pollNow } = useBackgroundTasks();

  const canQuery = !isAdmin || !!currentTenantId;
  const search = filters?.search?.trim().toLowerCase() ?? '';
  const category = filters?.category && filters.category !== 'all'
    ? filters.category
    : undefined;
  const type = filters?.type || 'all';

  const productsQuery = useQuery({
    queryKey: queryKeys.pricing.products(currentTenantId, category),
    queryFn: async ({ signal }) => {
      const params: { category?: string } = {};
      if (category) params.category = category;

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
    enabled: productsEnabled && canQuery,
  });

  const servicesQuery = useQuery({
    queryKey: queryKeys.pricing.services(currentTenantId, category),
    queryFn: async ({ signal }) => {
      const params: { category?: string } = {};
      if (category) params.category = category;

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
    enabled: servicesEnabled && canQuery,
  });

  const pricesQuery = useQuery({
    queryKey: queryKeys.pricing.prices(currentTenantId),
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
    enabled: pricesEnabled && canQuery,
  });

  const whitelist = useQuery({
    queryKey: queryKeys.pricing.whitelist(currentTenantId),
    queryFn: ({ signal }) => pricingApi.getWhitelist(signal),
    enabled: whitelistEnabled && canQuery,
  });

  const allProducts = productsQuery.data || [];
  const allServices = servicesQuery.data || [];
  const allPrices = pricesQuery.data || [];

  // Поиск по названию/SKU на backend для products/services не реализован,
  // поэтому фильтруем уже загруженную страницу локально и не отправляем
  // бесполезный параметр search в API (иначе каждый клик «Найти» делал бы
  // лишний запрос без изменения результата).
  const filteredProducts = useMemo(() => {
    if (type !== 'all' && type !== 'products') return [];
    if (!search) return allProducts;
    return allProducts.filter(
      (product) =>
        product.name.toLowerCase().includes(search) ||
        product.sku.toLowerCase().includes(search),
    );
  }, [allProducts, type, search]);

  const filteredServices = useMemo(() => {
    if (type !== 'all' && type !== 'services') return [];
    if (!search) return allServices;
    return allServices.filter(
      (service) =>
        service.name.toLowerCase().includes(search) ||
        service.description.toLowerCase().includes(search),
    );
  }, [allServices, type, search]);

  const searchPrice = useMutation({
    mutationFn: pricingApi.searchPrice,
  });

  const invalidateProducts = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.productsRoot });
    // PricesTab показывает названия товаров/услуг — цены зависят от них.
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.pricesRoot });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const invalidateServices = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.servicesRoot });
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.pricesRoot });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const invalidatePrices = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.pricesRoot });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.summaryRoot });
  };

  const createProduct = useMutation({
    mutationFn: pricingApi.createProduct,
    onSuccess: invalidateProducts,
  });

  const updateProduct = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updateProduct>[1] }) =>
      pricingApi.updateProduct(id, data),
    onSuccess: invalidateProducts,
  });

  const deleteProduct = useMutation({
    mutationFn: pricingApi.deleteProduct,
    onSuccess: invalidateProducts,
  });

  const createService = useMutation({
    mutationFn: pricingApi.createService,
    onSuccess: invalidateServices,
  });

  const updateService = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updateService>[1] }) =>
      pricingApi.updateService(id, data),
    onSuccess: invalidateServices,
  });

  const deleteService = useMutation({
    mutationFn: pricingApi.deleteService,
    onSuccess: invalidateServices,
  });

  const createPrice = useMutation({
    mutationFn: pricingApi.createPrice,
    onSuccess: invalidatePrices,
  });

  const updatePrice = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof pricingApi.updatePrice>[1] }) =>
      pricingApi.updatePrice(id, data),
    onSuccess: invalidatePrices,
  });

  const deletePrice = useMutation({
    mutationFn: pricingApi.deletePrice,
    onSuccess: invalidatePrices,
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

  const addToWhitelist = useMutation({
    mutationFn: pricingApi.addToWhitelist,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.whitelistRoot });
    },
  });

  const removeFromWhitelist = useMutation({
    mutationFn: pricingApi.removeFromWhitelist,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.pricing.whitelistRoot });
    },
  });

  const refetchWhitelist = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.pricing.whitelistRoot });
  };

  const allCategories = useMemo(
    () =>
      Array.from(
        new Set([
          ...allProducts.map((p) => p.category),
          ...allServices.map((s) => s.category),
        ]),
      ).filter(Boolean),
    [allProducts, allServices],
  );

  const isLoading =
    (productsEnabled && productsQuery.isLoading) ||
    (servicesEnabled && servicesQuery.isLoading) ||
    (pricesEnabled && pricesQuery.isLoading);

  const isError =
    (productsEnabled && productsQuery.isError) ||
    (servicesEnabled && servicesQuery.isError) ||
    (pricesEnabled && pricesQuery.isError);

  return {
    products: filteredProducts,
    services: filteredServices,
    prices: allPrices,
    allProducts,
    allServices,
    allCategories,
    isLoading,
    isError,
    refetch: () => {
      if (productsEnabled) productsQuery.refetch();
      if (servicesEnabled) servicesQuery.refetch();
      if (pricesEnabled) pricesQuery.refetch();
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
