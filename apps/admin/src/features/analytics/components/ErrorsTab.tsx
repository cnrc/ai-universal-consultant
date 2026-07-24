import { Card, CardContent } from '@/shared/components/ui';
import type { ErrorStats } from '../api/analytics-api';
import { AlertCircle,CheckCircle, AlertTriangle, XCircle } from 'lucide-react';

interface ErrorsTabProps {
  errors: ErrorStats[];
}

export function ErrorsTab({ errors }: ErrorsTabProps) {
  const totalErrors = errors.reduce((sum, e) => sum + e.count, 0);

  if (errors.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-12 text-center">
        <CheckCircle className="w-16 h-16 text-green-500 mb-4" />
        <p className="text-muted-foreground">Ошибок не обнаружено</p>
        <p className="text-sm text-muted-foreground/70">Все системы работают штатно</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2 text-muted-foreground text-sm">
              <XCircle className="w-4 h-4" />
              Всего ошибок
            </div>
            <div className="text-2xl font-bold mt-1">{totalErrors.toLocaleString()}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2 text-muted-foreground text-sm">
              <AlertCircle className="w-4 h-4" />
              Типов ошибок
            </div>
            <div className="text-2xl font-bold mt-1">{errors.length}</div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-muted/50">
                <tr>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Код ошибки
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Описание
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Количество
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    % от всех ошибок
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Статус
                  </th>
                </tr>
              </thead>
              <tbody>
                {errors.map((error) => {
                  const percentage = totalErrors > 0
                    ? ((error.count / totalErrors) * 100).toFixed(1)
                    : 0;
                  const isCritical = error.count > totalErrors / 3;
                  return (
                    <tr key={error.code} className="border-t hover:bg-muted/50 transition-colors">
                      <td className="py-3 px-4">
                        <span className="font-mono text-sm text-red-600">{error.code}</span>
                      </td>
                      <td className="py-3 px-4 text-muted-foreground">{error.description}</td>
                      <td className="py-3 px-4 font-medium">{error.count}</td>
                      <td className="py-3 px-4">{percentage}%</td>
                      <td className="py-3 px-4">
                        <span className={`inline-flex items-center gap-1.5 font-medium ${isCritical ? 'text-red-600' : 'text-yellow-600'}`}>
                          {isCritical ? (
                            <XCircle className="w-4 h-4" />
                          ) : (
                            <AlertTriangle className="w-4 h-4" />
                          )}
                          {isCritical ? 'Критично' : 'Обычная'}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}