'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { inviteApi } from './api/invite-api';
import { extractInviteToken } from './lib/invite-token';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/shared/components/ui/Card';
import { Button } from '@/shared/components/ui/Button';
import { Input } from '@/shared/components/ui/Input';
import { Label } from '@/shared/components/ui/Label';
import { useToast } from '@/shared/hooks/use-toast';
import {
  acceptInviteSchema,
  extractApiErrorMessage,
  type AcceptInviteValues,
} from '@/shared/lib/schemas';

export function AcceptInvitePage() {
  const router = useRouter();
  const { success, error } = useToast();
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<AcceptInviteValues>({
    resolver: zodResolver(acceptInviteSchema),
    defaultValues: { password: '', confirm: '' },
  });

  useEffect(() => {
    setToken(extractInviteToken(window.location.hash));
    // Убираем токен из адресной строки и истории браузера.
    window.history.replaceState(null, '', window.location.pathname);
    setReady(true);
  }, []);

  const onSubmit = handleSubmit(async (values) => {
    if (!token) return;
    try {
      await inviteApi.accept(token, values.password);
      success('Пароль установлен. Теперь можно войти.');
      router.push('/login');
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось принять приглашение'));
    }
  });

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <div className="w-full max-w-100">
        <Card className="border-border shadow-lg">
          <CardHeader className="space-y-1">
            <CardTitle className="text-xl font-semibold">Приглашение в AI Universal Consultant</CardTitle>
            <CardDescription>Придумайте пароль для входа в админ-панель</CardDescription>
          </CardHeader>

          <CardContent>
            {!ready ? null : !token ? (
              <p className="text-sm text-destructive">
                Ссылка-приглашение повреждена или неполная. Попросите администратора выдать новую.
              </p>
            ) : (
              <form onSubmit={onSubmit} className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="password">Пароль</Label>
                  <Input
                    id="password"
                    type="password"
                    autoComplete="new-password"
                    disabled={isSubmitting}
                    {...register('password')}
                  />
                  {errors.password && (
                    <p className="text-sm text-destructive">{errors.password.message}</p>
                  )}
                </div>

                <div className="space-y-2">
                  <Label htmlFor="confirm">Повторите пароль</Label>
                  <Input
                    id="confirm"
                    type="password"
                    autoComplete="new-password"
                    disabled={isSubmitting}
                    {...register('confirm')}
                  />
                  {errors.confirm && (
                    <p className="text-sm text-destructive">{errors.confirm.message}</p>
                  )}
                </div>

                <Button type="submit" className="w-full" disabled={isSubmitting}>
                  {isSubmitting ? 'Сохранение...' : 'Задать пароль'}
                </Button>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
