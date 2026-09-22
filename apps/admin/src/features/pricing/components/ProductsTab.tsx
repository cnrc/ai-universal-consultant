import { useState, useMemo, memo } from 'react';
import { Plus, Edit, Trash2, Search, X } from 'lucide-react';
import { Card, CardContent, Button, Pagination } from '@/shared/components/ui';
import { Product } from '../hooks/use-pricing';

interface ProductsTabProps {
  products: Product[];
  categories: string[];
  pageSize?: number;
  onAdd?: () => void;
  onEdit?: (product: Product) => void;
  onDelete?: (id: string) => void;
  onSearch?: (query: string) => void;
  onFilterCategory?: (category: string) => void;
  searchQuery?: string;
  selectedCategory?: string;
}

export const ProductsTab = memo(function ProductsTab({
  products,
  categories,
  pageSize = 10,
  onAdd,
  onEdit,
  onDelete,
  onSearch,
  onFilterCategory,
  searchQuery = '',
  selectedCategory = 'all',
}: ProductsTabProps) {
  const [localSearch, setLocalSearch] = useState(searchQuery);
  const [currentPage, setCurrentPage] = useState(1);

  const totalPages = Math.ceil(products.length / pageSize);
  const safeCurrentPage = Math.min(currentPage, Math.max(1, totalPages));

  const paginatedProducts = useMemo(() => {
    const startIndex = (safeCurrentPage - 1) * pageSize;
    return products.slice(startIndex, startIndex + pageSize);
  }, [products, safeCurrentPage, pageSize]);

  const handleSearch = () => {
    if (onSearch) onSearch(localSearch);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      handleSearch();
    }
  };

  const handleClear = () => {
    setLocalSearch('');
    if (onSearch) onSearch('');
  };

  if (products.length === 0) {
    return (
      <div className="text-center py-12 border rounded-lg">
        <p className="text-muted-foreground">Товары не добавлены</p>
        {onAdd && (
          <Button onClick={onAdd} className="mt-3">
            <Plus className="w-4 h-4" />
            Добавить товар
          </Button>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Панель поиска и фильтрации */}
      <div className="flex flex-wrap gap-3 items-center">
        <div className="flex items-center gap-2 flex-1 min-w-50">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
            <input
              type="text"
              placeholder="Поиск по названию или SKU..."
              value={localSearch}
              onChange={(e) => setLocalSearch(e.target.value)}
              onKeyDown={handleKeyDown}
              className="w-full pl-9 pr-8 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            />
            {localSearch && (
              <button
                onClick={handleClear}
                className="absolute right-3 top-1/2 -translate-y-1/2 p-0.5 rounded hover:bg-muted transition-colors"
              >
                <X className="w-4 h-4 text-muted-foreground" />
              </button>
            )}
          </div>
          <button
            onClick={handleSearch}
            className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors whitespace-nowrap"
          >
            Найти
          </button>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={selectedCategory}
            onChange={(e) => onFilterCategory?.(e.target.value)}
            className="px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
          >
            <option value="all">Все категории</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>{cat}</option>
            ))}
          </select>
        </div>

        {onAdd && (
          <Button onClick={onAdd} className="whitespace-nowrap">
            <Plus className="w-4 h-4" />
            Добавить товар
          </Button>
        )}
      </div>

      {/* Результаты */}
      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    SKU
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Название
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Категория
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Ед.
                  </th>
                  <th className="text-right py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Действия
                  </th>
                </tr>
              </thead>
              <tbody>
                {paginatedProducts.map((product) => (
                  <tr key={product.id} className="border-t hover:bg-muted/50 transition-colors">
                    <td className="py-3 px-4 font-mono text-sm">{product.sku || '—'}</td>
                    <td className="py-3 px-4 font-medium">{product.name}</td>
                    <td className="py-3 px-4 text-muted-foreground">{product.category}</td>
                    <td className="py-3 px-4 text-muted-foreground">{product.unit}</td>
                    <td className="py-3 px-4 text-right">
                      <div className="flex justify-end gap-1">
                        {onEdit && (
                          <button
                            onClick={() => onEdit(product)}
                            className="p-1 rounded hover:bg-muted transition-colors"
                            aria-label="Редактировать"
                          >
                            <Edit className="w-4 h-4" />
                          </button>
                        )}
                        {onDelete && (
                          <button
                            onClick={() => onDelete(product.id)}
                            className="p-1 rounded hover:bg-muted transition-colors text-destructive"
                            aria-label="Удалить"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {products.length === 0 && (
            <div className="text-center py-8 text-muted-foreground text-sm">
              Ничего не найдено
            </div>
          )}
        </CardContent>

        <Pagination
          currentPage={safeCurrentPage}
          totalItems={products.length}
          pageSize={pageSize}
          onPageChange={setCurrentPage}
          className="px-4 pb-2"
        />
      </Card>
    </div>
  );
});