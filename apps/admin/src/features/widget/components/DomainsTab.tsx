import { useState } from 'react';
import dynamic from 'next/dynamic';
import { Plus, Globe, Trash2, AlertTriangle } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import { ApiKeyDomain, ApiKey } from '../hooks/use-widget';

const AddDomainModal = dynamic(
  () => import('./AddDomainModal').then((m) => m.AddDomainModal),
  { ssr: false },
);

interface DomainsTabProps {
  domains: ApiKeyDomain[];
  apiKeys: ApiKey[];
  onAdd?: (data: { api_key_id: string; domain_name: string }) => Promise<void>;
  onDelete?: (id: string) => void;
  isAdding?: boolean;
}

export function DomainsTab({ 
  domains, 
  apiKeys, 
  onAdd, 
  onDelete,
  isAdding = false 
}: DomainsTabProps) {
  const [isModalOpen, setIsModalOpen] = useState(false);

  const formatDate = (date: string) => {
    return new Date(date).toLocaleDateString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <button
          onClick={() => setIsModalOpen(true)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
        >
          <Plus className="w-4 h-4" />
          Добавить домен
        </button>
      </div>

      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Домен
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    API-ключ
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Добавлен
                  </th>
                  <th className="text-right py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Действия
                  </th>
                </tr>
              </thead>
              <tbody>
                {domains.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="text-center py-8 text-muted-foreground">
                      Домены не добавлены
                    </td>
                  </tr>
                ) : (
                  domains.map((domain) => {
                    const keyName = apiKeys.find(k => k.id === domain.api_key_id)?.name || domain.api_key_id.slice(0, 8);
                    return (
                      <tr key={domain.id} className="border-t hover:bg-muted/50 transition-colors">
                        <td className="py-3 px-4">
                          <div className="flex items-center gap-2">
                            <Globe className="w-4 h-4 text-muted-foreground" />
                            <span className="font-mono text-sm">{domain.domain_name}</span>
                          </div>
                        </td>
                        <td className="py-3 px-4 text-muted-foreground text-sm">
                          {keyName}
                        </td>
                        <td className="py-3 px-4 text-muted-foreground">
                          {formatDate(domain.created_at)}
                        </td>
                        <td className="py-3 px-4 text-right">
                          {onDelete && (
                            <button
                              onClick={() => onDelete(domain.id)}
                              className="p-1 rounded hover:bg-muted transition-colors text-destructive"
                              aria-label="Удалить"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      <div className="bg-yellow-50 border border-yellow-200 rounded-lg p-4 text-sm text-yellow-800 flex items-start gap-3">
        <AlertTriangle className="w-5 h-5 text-yellow-600 shrink-0" />
        <div>
          <p className="font-medium">Внимание</p>
          <p className="text-yellow-700">
            Виджет будет работать только на доменах из этого списка. Запросы с других источников отклоняются.
          </p>
        </div>
      </div>

      {isModalOpen && (
        <AddDomainModal
          open
          onOpenChange={setIsModalOpen}
          apiKeys={apiKeys}
          onAdd={onAdd || (async () => {})}
          isAdding={isAdding}
        />
      )}
    </div>
  );
}