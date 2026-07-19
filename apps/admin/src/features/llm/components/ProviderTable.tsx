import { Edit, Trash2, Eye } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import { LLMProvider } from '../hooks/use-llm';
import { ProviderStatusBadge } from './ProviderStatusBadge';

interface ProviderTableProps {
  providers: LLMProvider[];
  onEdit?: (provider: LLMProvider) => void;
  onDelete?: (id: string) => void;
  onView?: (provider: LLMProvider) => void;
}

export function ProviderTable({
  providers,
  onEdit,
  onDelete,
  onView,
}: ProviderTableProps) {
  if (providers.length === 0) {
    return (
      <div className="text-center py-12 border rounded-lg">
        <p className="text-muted-foreground">LLM-провайдеры не подключены</p>
      </div>
    );
  }

  const formatDate = (date: string) => {
    return new Date(date).toLocaleDateString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  };

  return (
    <Card>
      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/50">
              <tr>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Провайдер
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Модель
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Настройки
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Организация
                </th>
                <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Обновлена
                </th>
                <th className="text-right py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                  Действия
                </th>
              </tr>
            </thead>
            <tbody>
              {providers.map((provider) => (
                <tr key={provider.id} className="border-t hover:bg-muted/50 transition-colors">
                  <td className="py-3 px-4">
                    <ProviderStatusBadge providerType={provider.provider_type} />
                  </td>
                  <td className="py-3 px-4 font-mono text-sm">{provider.model_name}</td>
                  <td className="py-3 px-4 text-muted-foreground text-xs font-mono">
                    {JSON.stringify(provider.settings)}
                  </td>
                  <td className="py-3 px-4 text-muted-foreground text-sm">
                    {provider.organization_name}
                  </td>
                  <td className="py-3 px-4 text-muted-foreground text-sm">
                    {formatDate(provider.updated_at)}
                  </td>
                  <td className="py-3 px-4 text-right">
                    <div className="flex justify-end gap-1">
                      {onView && (
                        <button
                          onClick={() => onView(provider)}
                          className="p-1 rounded hover:bg-muted transition-colors"
                          aria-label="Просмотр"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                      )}
                      {onEdit && (
                        <button
                          onClick={() => onEdit(provider)}
                          className="p-1 rounded hover:bg-muted transition-colors"
                          aria-label="Редактировать"
                        >
                          <Edit className="w-4 h-4" />
                        </button>
                      )}
                      {onDelete && (
                        <button
                          onClick={() => onDelete(provider.id)}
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
      </CardContent>
    </Card>
  );
}