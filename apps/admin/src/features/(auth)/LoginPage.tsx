'use client';

import { useRouter } from 'next/navigation';
import { Button, Input, Label, Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/shared/components/ui';
import { Lock } from 'lucide-react';

export function LoginPage() {
  const router = useRouter();

  const handleLogin = () => {
    localStorage.setItem('isAuthenticated', 'true');
    router.push('/dashboard');
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-muted/20 p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <div className="flex items-center justify-center gap-3 mb-2">
            <div className="w-10 h-10 rounded-lg bg-primary text-primary-foreground flex items-center justify-center font-bold text-lg">
              AI
            </div>
            <span className="font-semibold text-lg">AI Universal Consultant</span>
          </div>
          <CardTitle className="text-xl">Вход в админ-панель</CardTitle>
          <CardDescription>Введите учётные данные для входа</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); handleLogin(); }}>
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" placeholder="you@company.com" defaultValue="admin@ai-consultant.com" />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Пароль</Label>
              <Input id="password" type="password" placeholder="••••••••" defaultValue="••••••••••" />
            </div>
            <Button className="w-full" size="lg" type="submit">
              Войти
            </Button>
          </form>

          <div className="mt-6 pt-4 border-t">
            <p className="text-sm text-muted-foreground text-center mb-3">Демо-доступ</p>
            <div className="space-y-2">
              <Button variant="outline" className="w-full justify-start" onClick={handleLogin}>
                <span className="flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-primary text-primary-foreground flex items-center justify-center text-xs font-bold">ДА</span>
                  <span className="flex flex-col items-start">
                    <span className="font-medium">Дарья Админова</span>
                    <span className="text-xs text-muted-foreground">Администратор</span>
                  </span>
                  <span className="ml-auto text-xs text-muted-foreground">🔓 demo</span>
                </span>
              </Button>
              <Button variant="outline" className="w-full justify-start" onClick={handleLogin}>
                <span className="flex items-center gap-2">
                  <span className="w-8 h-8 rounded-full bg-blue-500 text-white flex items-center justify-center text-xs font-bold">ИМ</span>
                  <span className="flex flex-col items-start">
                    <span className="font-medium">Иван Менеджеров</span>
                    <span className="text-xs text-muted-foreground">Менеджер</span>
                  </span>
                  <span className="ml-auto text-xs text-muted-foreground">🔓 demo</span>
                </span>
              </Button>
            </div>
          </div>

          <div className="mt-4 text-center text-xs text-muted-foreground flex items-center justify-center gap-2">
            <Lock className="w-3 h-3" />
            Доступ защищён и журналируется
          </div>
        </CardContent>
      </Card>
    </div>
  );
}