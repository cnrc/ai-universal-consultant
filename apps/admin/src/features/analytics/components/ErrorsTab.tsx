// src/features/analytics/components/ErrorsTab.tsx
import { Card, CardContent } from '@/shared/components/ui';
import { ErrorStats } from '../hooks/use-analytics';

interface ErrorsTabProps {
  errors: ErrorStats[];
}

export function ErrorsTab({ errors }: ErrorsTabProps) {
  const totalErrors = errors.reduce((sum, e) => sum + e.count, 0);

  return (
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
              </tr>
            </thead>
            <tbody>
              {errors.map((error) => {
                const percentage = totalErrors > 0
                  ? ((error.count / totalErrors) * 100).toFixed(1)
                  : 0;
                return (
                  <tr key={error.code} className="border-t hover:bg-muted/50 transition-colors">
                    <td className="py-3 px-4">
                      <span className="font-mono text-sm text-red-600">{error.code}</span>
                    </td>
                    <td className="py-3 px-4 text-muted-foreground">{error.description}</td>
                    <td className="py-3 px-4">{error.count}</td>
                    <td className="py-3 px-4">{percentage}%</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}