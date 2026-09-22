import { memo } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui';
import { Badge } from '@/shared/components/ui';
import { useSettings } from '../hooks/use-settings';

export const TechnicalSection = memo(function TechnicalSection() {
  const { technical } = useSettings();

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Технические данные
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div>
          <div className="text-sm text-muted-foreground">API Base URL</div>
          <div className="font-mono text-sm break-all">{technical.apiBaseUrl}</div>
        </div>

        <div>
          <div className="text-sm text-muted-foreground">Статус подключения</div>
          <Badge variant={technical.status === 'connected' ? 'success' : 'destructive'}>
            {technical.status === 'connected' ? 'Подключено' : 'Отключено'}
          </Badge>
        </div>

        <div className="grid grid-cols-2 gap-4 pt-2">
          <div>
            <div className="text-sm text-muted-foreground">Версия фронтенда</div>
            <div className="font-mono text-sm">{technical.frontendVersion}</div>
          </div>
          <div>
            <div className="text-sm text-muted-foreground">Версия бекенда</div>
            <div className="font-mono text-sm">{technical.backendVersion}</div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
});