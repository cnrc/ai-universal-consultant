// src/features/analytics/components/AgentsTab.tsx
import { Card, CardContent } from '@/shared/components/ui';
import { AgentStats } from '../hooks/use-analytics';
import { Badge } from '@/shared/components/ui';

interface AgentsTabProps {
  agents: AgentStats[];
}

export function AgentsTab({ agents }: AgentsTabProps) {
  return (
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
                    <span className={agent.escalations > 6 ? 'text-red-600' : 'text-yellow-600'}>
                      {agent.escalations}%
                    </span>
                  </td>
                  <td className="py-3 px-4">
                    <Badge variant={agent.success > 90 ? 'success' : 'warning'}>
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
  );
}