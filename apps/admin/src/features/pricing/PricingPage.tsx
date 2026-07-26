'use client';

import { useState } from 'react';
import { usePricing, Product, Service, PriceItem } from './hooks/use-pricing';
import { ProductsTab } from './components/ProductsTab';
import { ServicesTab } from './components/ServicesTab';
import { PricesTab } from './components/PricesTab';
import { ImportTab } from './components/ImportTab';
import { LookupTab } from './components/LookupTab';
import { ProductModal } from './components/ProductModal';
import { ServiceModal } from './components/ServiceModal';
import { PriceModal } from './components/PriceModal';
import { Alert, AlertDescription } from '@/shared/components/ui/Alert';
import { Button } from '@/shared/components/ui/Button';
import { Icons } from '@/shared/components/ui/Icons';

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

interface PriceModalState {
  isOpen: boolean;
  price?: PriceItem | null;
}

export function PricingPage() {
  const [activeTab, setActiveTab] = useState<TabType>('products');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('all');
  
  const [productModal, setProductModal] = useState<ProductModalState>({ isOpen: false });
  const [serviceModal, setServiceModal] = useState<ServiceModalState>({ isOpen: false });
  const [priceModal, setPriceModal] = useState<PriceModalState>({ isOpen: false });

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
  } = usePricing({
    search: searchQuery,
    category: selectedCategory === 'all' ? undefined : selectedCategory,
  });

  const handleSearch = (query: string) => {
    setSearchQuery(query);
  };

  const handleFilterCategory = (category: string) => {
    setSelectedCategory(category);
  };

  const handleDeleteProduct = (id: string) => {
    if (window.confirm('Удалить товар?')) {
      deleteProduct.mutate(id);
    }
  };

  const handleDeleteService = (id: string) => {
    if (window.confirm('Удалить услугу?')) {
      deleteService.mutate(id);
    }
  };

  const handleDeletePrice = (id: string) => {
    if (window.confirm('Удалить цену?')) {
      deletePrice.mutate(id);
    }
  };
  
  const handleSavePrice = async (data: {
    product_id?: string;
    service_id?: string;
    price: number;
    currency?: string;
  }) => {
    if (priceModal.price) {
      await updatePrice.mutateAsync({ id: priceModal.price.id, data });
    } else {
      await createPrice.mutateAsync(data);
    }
    setPriceModal({ isOpen: false, price: null });
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="animate-pulse text-muted-foreground">Загрузка...</div>
      </div>
    );
  }

  if (isError) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <Alert variant="destructive" className="max-w-md">
          <Icons.AlertCircle className="h-4 w-4" />
          <AlertDescription>
            Ошибка загрузки данных
            <Button
              variant="outline"
              size="sm"
              className="mt-2"
              onClick={() => refetch()}
            >
              <Icons.RefreshCw className="h-4 w-4 mr-1" />
              Попробовать снова
            </Button>
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  const renderTab = () => {
    switch (activeTab) {
      case 'products':
        return (
          <ProductsTab
            products={products}
            categories={allCategories}
            onAdd={() => setProductModal({ isOpen: true, product: undefined })}
            onEdit={(product) => setProductModal({ isOpen: true, product })}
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
            onAdd={() => setServiceModal({ isOpen: true, service: undefined })}
            onEdit={(service) => setServiceModal({ isOpen: true, service })}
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
            products={allProducts.map((p) => ({
              id: p.id,
              name: p.name,
              sku: p.sku,
            }))}
            services={allServices.map((s) => ({
              id: s.id,
              name: s.name,
            }))}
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

      {renderTab()}

      {/* Модалка товаров */}
      <ProductModal
        isOpen={productModal.isOpen}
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

      {/* Модалка услуг */}
      <ServiceModal
        isOpen={serviceModal.isOpen}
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

      {/* Модалка цен */}
      <PriceModal
        isOpen={priceModal.isOpen}
        onClose={() => setPriceModal({ isOpen: false, price: null })}
        onSave={handleSavePrice}
        initialData={priceModal.price}
        products={allProducts.map((p) => ({
          id: p.id,
          name: p.name,
          sku: p.sku,
        }))}
        services={allServices.map((s) => ({
          id: s.id,
          name: s.name,
        }))}
        isLoading={createPrice.isPending || updatePrice.isPending}
      />
    </div>
  );
}