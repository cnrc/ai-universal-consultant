import { useState } from 'react';
import { Search } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import { usePricing } from '../hooks/use-pricing';

interface SearchResult {
  name: string;
  price: number;
  currency: string;
}

export function LookupTab() {
  const { searchPrice } = usePricing(undefined, {
    products: false,
    services: false,
    prices: false,
    whitelist: false,
  });
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<SearchResult | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleSearch = async () => {
    if (!query.trim()) return;
    
    setIsLoading(true);
    try {
      const response = await searchPrice.mutateAsync(query);
      
      if (response && typeof response === 'object') {
        const data = response as Record<string, unknown>;
        setResult({
          name: String(data.name || query),
          price: Number(data.price || 0),
          currency: String(data.currency || 'RUB'),
        });
      } else {
        setResult(null);
      }
    } catch {
      setResult(null);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="space-y-4 max-w-xl">
      <Card>
        <CardContent className="p-6">
          <div className="flex gap-3 items-end">
            <div className="flex-1 space-y-2">
              <label className="text-sm font-medium">
                SKU товара или название услуги
              </label>
              <input
                type="text"
                placeholder="Например: SKU-1042 или «Диагностика»"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
                className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>
            <button
              onClick={handleSearch}
              disabled={isLoading}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors disabled:opacity-50"
            >
              <Search className="w-4 h-4 inline mr-2" />
              {isLoading ? 'Поиск...' : 'Найти'}
            </button>
          </div>
        </CardContent>
      </Card>

      {result && (
        <Card>
          <CardContent className="p-6">
            <div className="font-medium">{result.name}</div>
            <div className="text-3xl font-bold mt-2">
              {result.price === 0 ? 'Бесплатно' : result.price.toLocaleString('ru-RU')} {result.currency}
            </div>
          </CardContent>
        </Card>
      )}

      {result === null && query && !isLoading && (
        <div className="text-center py-6 text-muted-foreground">
          Ничего не найдено
        </div>
      )}
    </div>
  );
}