'use client';

import { useCallback, useMemo, useState } from 'react';
import dynamic from 'next/dynamic';
import { usePricing, Product, Service } from './hooks/use-pricing';
import { DataState } from '@/shared/components/ui';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';

// Только активная вкладка реально нужна на экране — грузим остальные по требованию.
const ProductsTab = dynamic(() => import('./components/ProductsTab').then((m) => m.ProductsTab));
const ServicesTab = dynamic(() => import('./components/ServicesTab').then((m) => m.ServicesTab));
const PricesTab = dynamic(() => import('./components/PricesTab').then((m) => m.PricesTab));
const ImportTab = dynamic(() => import('./components/ImportTab').then((m) => m.ImportTab));
const LookupTab = dynamic(() => import('./components/LookupTab').then((m) => m.LookupTab));

// Модалки нужны только когда открыты — не в первом бандле страницы.
const ProductModal = dynamic(() => import('./components/ProductModal').then((m) => m.ProductModal), { ssr: false });
const ServiceModal = dynamic(() => import('./components/ServiceModal').then((m) => m.ServiceModal), { ssr: false });

type TabType = 'products' | 'services' | 'prices' | 'import' | 'lookup';

const TABS: { id: TabType; label: string }[] = [
  { id: 'products', label: 'Товары' },
  { id: 'services', label: 'Услуги' },
  { id: 'prices', label: 'Цены' },
  { id: 'import', label: 'Импорт' },
  { id: 'lookup', label: 'Поиск цены' },
];

interface ProductModalState {
  isOpen: boolean;
  product?: Product;
}

interface ServiceModalState {
  isOpen: boolean;
  service?: Service;
}

export function PricingPage() {
  const [activeTab, setActiveTab] = useState<TabType>('products');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('all');

  const [productModal, setProductModal] = useState<ProductModalState>({ isOpen: false });
  const [serviceModal, setServiceModal] = useState<ServiceModalState>({ isOpen: false });

  // Какие каталоги реально нужны активной вкладке:
  // - Товары/Услуги: products + services (общий список категорий);
  // - Цены: products + services (имена позиций) + prices;
  // - Импорт: только whitelist (внутри ImportTab);
  // - Поиск цены: ничего до действия.
  const queryOptions = useMemo(() => {
    const catalogTab = activeTab === 'products' || activeTab === 'services';
    return {
      products: catalogTab || activeTab === 'prices',
      services: catalogTab || activeTab === 'prices',
      prices: activeTab === 'prices',
      whitelist: false,
    };
  }, [activeTab]);

  const {
    products,
    services,
    prices,
    allProducts,
    allServices,
    allCategories,
    isLoading,
    isError,
    createProduct,
    updateProduct,
    deleteProduct,
    createService,
    updateService,
    deleteService,
    createPrice,
    updatePrice,
    deletePrice,
    refetch,
  } = usePricing(
    {
      search: searchQuery,
      category: selectedCategory === 'all' ? undefined : selectedCategory,
    },
    queryOptions,
  );

  usePagePerformance('pricing', isLoading);

  const productOptions = useMemo(
    () =>
      allProducts.map((p) => ({
        id: p.id,
        name: p.name,
        sku: p.sku,
      })),
    [allProducts],
  );

  const serviceOptions = useMemo(
    () =>
      allServices.map((s) => ({
        id: s.id,
        name: s.name,
      })),
    [allServices],
  );

  const handleSearch = useCallback((query: string) => {
    setSearchQuery(query);
  }, []);

  const handleFilterCategory = useCallback((category: string) => {
    setSelectedCategory(category);
  }, []);

  const handleDeleteProduct = useCallback(
    (id: string) => {
      if (window.confirm('Удалить товар?')) {
        deleteProduct.mutate(id);
      }
    },
    [deleteProduct],
  );

  const handleDeleteService = useCallback(
    (id: string) => {
      if (window.confirm('Удалить услугу?')) {
        deleteService.mutate(id);
      }
    },
    [deleteService],
  );

  const handleDeletePrice = useCallback(
    (id: string) => {
      if (window.confirm('Удалить цену?')) {
        deletePrice.mutate(id);
      }
    },
    [deletePrice],
  );

  const openCreateProduct = useCallback(
    () => setProductModal({ isOpen: true, product: undefined }),
    [],
  );
  const openEditProduct = useCallback(
    (product: Product) => setProductModal({ isOpen: true, product }),
    [],
  );
  const openCreateService = useCallback(
    () => setServiceModal({ isOpen: true, service: undefined }),
    [],
  );
  const openEditService = useCallback(
    (service: Service) => setServiceModal({ isOpen: true, service }),
    [],
  );

  // Вкладки "Импорт" и "Поиск цены" не зависят от загрузки товаров/услуг/цен —
  // их не нужно блокировать, пока грузятся остальные данные.
  const tabDependsOnCatalog = activeTab === 'products' || activeTab === 'services' || activeTab === 'prices';

  const renderTab = () => {
    switch (activeTab) {
      case 'products':
        return (
          <ProductsTab
            products={products}
            categories={allCategories}
            onAdd={openCreateProduct}
            onEdit={openEditProduct}
            onDelete={handleDeleteProduct}
            onSearch={handleSearch}
            onFilterCategory={handleFilterCategory}
            searchQuery={searchQuery}
            selectedCategory={selectedCategory}
          />
        );
      case 'services':
        return (
          <ServicesTab
            services={services}
            categories={allCategories}
            onAdd={openCreateService}
            onEdit={openEditService}
            onDelete={handleDeleteService}
            onSearch={handleSearch}
            onFilterCategory={handleFilterCategory}
            searchQuery={searchQuery}
            selectedCategory={selectedCategory}
          />
        );
      case 'prices':
        return (
          <PricesTab
            prices={prices}
            products={productOptions}
            services={serviceOptions}
            onAdd={async (data) => {
              await createPrice.mutateAsync(data);
            }}
            onEdit={async (id, data) => {
              await updatePrice.mutateAsync({ id, data });
            }}
            onDelete={handleDeletePrice}
            isCreating={createPrice.isPending}
            isUpdating={updatePrice.isPending}
          />
        );
      case 'import':
        return <ImportTab />;
      case 'lookup':
        return <LookupTab />;
      default:
        return null;
    }
  };

  return (
    <PagePerfProfiler id="pricing">
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Прайс-лист</h1>
        <p className="text-muted-foreground text-sm">
          Товары, услуги и цены для агентов
        </p>
      </div>

      <div className="flex gap-6 border-b overflow-x-auto">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`pb-2 text-sm font-medium transition-colors border-b-2 whitespace-nowrap ${
              activeTab === tab.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {tabDependsOnCatalog && (isLoading || isError) ? (
        <DataState
          isLoading={isLoading}
          isError={isError}
          onRetry={refetch}
          loadingLabel="Загружаем прайс-лист…"
          errorLabel="Не удалось загрузить данные"
        />
      ) : (
        renderTab()
      )}

      {/* Модалка товаров */}
      {productModal.isOpen && (
        <ProductModal
          isOpen
          onClose={() => setProductModal({ isOpen: false, product: undefined })}
          initialData={productModal.product}
          onSave={async (data) => {
            if (productModal.product) {
              await updateProduct.mutateAsync({ id: productModal.product.id, data });
            } else {
              await createProduct.mutateAsync(data);
            }
            setProductModal({ isOpen: false, product: undefined });
          }}
        />
      )}

      {/* Модалка услуг */}
      {serviceModal.isOpen && (
        <ServiceModal
          isOpen
          onClose={() => setServiceModal({ isOpen: false, service: undefined })}
          initialData={serviceModal.service}
          onSave={async (data) => {
            if (serviceModal.service) {
              await updateService.mutateAsync({ id: serviceModal.service.id, data });
            } else {
              await createService.mutateAsync(data);
            }
            setServiceModal({ isOpen: false, service: undefined });
          }}
        />
      )}
    </div>
    </PagePerfProfiler>
  );
}
