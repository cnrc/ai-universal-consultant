import { memo } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui';
import { useSettings } from '../hooks/use-settings';
import { Badge } from '@/shared/components/ui';
import { Copy } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';

export const ProfileSection = memo(function ProfileSection() {
  const { success } = useToast();
  const { user } = useSettings();

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text);
    success('ID скопирован');
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Профиль пользователя
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-4">
          <div>
            <div className="text-sm text-muted-foreground">Email</div>
            <div className="font-medium">{user.email}</div>
          </div>
          <div>
            <div className="text-sm text-muted-foreground">Роль</div>
            <Badge variant={user.role === 'admin' ? 'default' : 'secondary'}>
              {user.roleLabel}
            </Badge>
          </div>
        </div>

        <div>
          <div className="text-sm text-muted-foreground">ID организации</div>
          <div className="flex items-center gap-2 mt-1">
            <code className="font-mono text-sm bg-muted px-3 py-1 rounded break-all">
              {user.organizationId ? `${user.organizationId.slice(0, 8)}…${user.organizationId.slice(-4)}` : '—'}
            </code>
            {user.organizationId && (
              <button
                onClick={() => handleCopy(user.organizationId)}
                className="p-1 rounded hover:bg-muted transition-colors shrink-0"
                aria-label="Копировать"
              >
                <Copy className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
});