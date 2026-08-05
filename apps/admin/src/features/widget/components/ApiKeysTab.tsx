import { Plus, Key, Copy, Trash2, RotateCw } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import { ApiKey } from '../hooks/use-widget';

interface ApiKeysTabProps {
  apiKeys: ApiKey[];
  onGenerate?: () => void;
  onRevoke?: (id: string) => void;
  onRotate?: (id: string) => void;
}

export function ApiKeysTab({ apiKeys, onGenerate, onRevoke, onRotate }: ApiKeysTabProps) {
  const formatDate = (date: string) => {
    return new Date(date).toLocaleDateString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  };

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  if (apiKeys.length === 0) {
    return (
      <div className="text-center py-12 border rounded-lg">
        <Key className="w-10 h-10 text-muted-foreground mx-auto mb-3" />
        <p className="text-muted-foreground">API-ключи ещё не выпущены</p>
        {onGenerate && (
          <button
            onClick={onGenerate}
            className="mt-3 inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
          >
            <Plus className="w-4 h-4" />
            Выпустить ключ
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        {onGenerate && (
          <button
            onClick={onGenerate}
            className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
          >
            <Plus className="w-4 h-4" />
            Выпустить ключ
          </button>
        )}
      </div>

      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Название
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Публичный ID
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Агент
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Создан
                  </th>
                  <th className="text-right py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Действия
                  </th>
                </tr>
              </thead>
              <tbody>
                {apiKeys.map((key) => (
                  <tr key={key.id} className="border-t hover:bg-muted/50 transition-colors">
                    <td className="py-3 px-4 font-medium">{key.name}</td>
                    <td className="py-3 px-4">
                      <div className="flex items-center gap-2">
                        <code className="font-mono text-xs bg-muted px-2 py-1 rounded">
                          {key.id.slice(0, 8)}...
                        </code>
                        <button
                          onClick={() => handleCopy(key.id)}
                          className="p-1 rounded hover:bg-muted transition-colors"
                          aria-label="Копировать"
                          title="Копировать ID"
                        >
                          <Copy className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                    <td className="py-3 px-4 text-muted-foreground">{key.agent_name}</td>
                    <td className="py-3 px-4 text-muted-foreground">{formatDate(key.created_at)}</td>
                    <td className="py-3 px-4 text-right">
                      <div className="flex justify-end gap-1">
                        {onRotate && (
                          <button
                            onClick={() => onRotate(key.id)}
                            className="p-1 rounded hover:bg-muted transition-colors"
                            aria-label="Ротировать"
                            title="Обновить ключ"
                          >
                            <RotateCw className="w-4 h-4" />
                          </button>
                        )}
                        {onRevoke && (
                          <button
                            onClick={() => onRevoke(key.id)}
                            className="p-1 rounded hover:bg-muted transition-colors text-destructive"
                            aria-label="Отозвать"
                            title="Удалить ключ"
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
    </div>
  );
}