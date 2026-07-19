'use client';

import { useState } from 'react';
import { usePricing } from './hooks/use-pricing';
import { ProductsTab } from './components/ProductsTab';
import { ServicesTab } from './components/ServicesTab';
import { PricesTab } from './components/PricesTab';
import { ImportTab } from './components/ImportTab';
import { LookupTab } from './components/LookupTab';

type TabType = 'products' | 'services' | 'prices' | 'import' | 'lookup';

const TABS: { id: TabType; label: string }[] = [
  { id: 'products', label: 'Товары' },
  { id: 'services', label: 'Услуги' },
  { id: 'prices', label: 'Цены' },
  { id: 'import', label: 'Импорт' },
  { id: 'lookup', label: 'Поиск цены' },
];

export function PricingPage() {
  const { products, services, prices, isLoading } = usePricing();
  const [activeTab, setActiveTab] = useState<TabType>('products');

  if (isLoading) {
    return <div className="text-center py-12">Загрузка...</div>;
  }

  const renderTab = () => {
    switch (activeTab) {
      case 'products':
        return <ProductsTab products={products} />;
      case 'services':
        return <ServicesTab services={services} />;
      case 'prices':
        return <PricesTab prices={prices} />;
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

      <div className="flex gap-6 border-b">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`pb-2 text-sm font-medium transition-colors border-b-2 ${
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
    </div>
  );
}