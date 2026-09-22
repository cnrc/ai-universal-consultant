import { memo, useMemo } from 'react';
import { Card, CardContent } from '@/shared/components/ui';
import type { AgentStats } from '../api/analytics-api';
import { Badge } from '@/shared/components/ui';
import { Bot, TrendingUp, CheckCircle, AlertTriangle } from 'lucide-react';

interface AgentsTabProps {
  agents: AgentStats[];
}

export const AgentsTab = memo(function AgentsTab({ agents }: AgentsTabProps) {
  const { totalRequests, avgSuccess } = useMemo(() => {
    const total = agents.reduce((sum, a) => sum + a.requests, 0);
    const avg = agents.length > 0
      ? (agents.reduce((sum, a) => sum + a.success, 0) / agents.length).toFixed(1)
      : '0.0';
    return { totalRequests: total, avgSuccess: avg };
  }, [agents]);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2 text-muted-foreground text-sm">
              <Bot className="w-4 h-4" />
              Всего агентов
            </div>
            <div className="text-2xl font-bold mt-1">{agents.length}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2 text-muted-foreground text-sm">
              <TrendingUp className="w-4 h-4" />
              Всего запросов
            </div>
            <div className="text-2xl font-bold mt-1">{totalRequests.toLocaleString()}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2 text-muted-foreground text-sm">
              <CheckCircle className="w-4 h-4" />
              Средняя успешность
            </div>
            <div className="text-2xl font-bold mt-1">
              {avgSuccess}%
            </div>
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
                    Агент
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Запросов
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Успешность
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Эскалации
                  </th>
                  <th className="text-left py-3 px-4 font-medium text-muted-foreground text-xs uppercase tracking-wider">
                    Статус
                  </th>
                </tr>
              </thead>
              <tbody>
                {agents.map((agent, index) => (
                  <tr key={index} className="border-t hover:bg-muted/50 transition-colors">
                    <td className="py-3 px-4 font-medium">{agent.name}</td>
                    <td className="py-3 px-4">{agent.requests.toLocaleString()}</td>
                    <td className="py-3 px-4">
                      <span className={agent.success > 90 ? 'text-green-600' : 'text-yellow-600'}>
                        {agent.success}%
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <span className={agent.escalations < 5 ? 'text-green-600' : 'text-yellow-600'}>
                        {agent.escalations}%
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <Badge variant={agent.success > 90 ? 'success' : 'warning'} className="flex items-center gap-1">
                        {agent.success > 90 ? (
                          <CheckCircle className="w-3 h-3" />
                        ) : (
                          <AlertTriangle className="w-3 h-3" />
                        )}
                        {agent.success > 90 ? 'Отлично' : 'Требует внимания'}
                      </Badge>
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
});