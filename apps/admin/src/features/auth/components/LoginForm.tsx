'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '../hooks/use-auth';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/shared/components/ui/Card';
import { Button } from '@/shared/components/ui/Button';
import { Input } from '@/shared/components/ui/Input';
import { Label } from '@/shared/components/ui/Label';
import { Alert, AlertDescription } from '@/shared/components/ui/Alert';
import { Checkbox } from '@/shared/components/ui/Checkbox';
import { Icon } from '@/shared/components/ui/Icons';
import { cn } from '@/shared/lib/utils';

interface LoginFormProps {
  redirectUrl?: string;
}

interface LoginFormData {
  email: string;
  password: string;
  rememberMe: boolean;
}

export function LoginForm({ redirectUrl = '/dashboard' }: LoginFormProps) {
  const router = useRouter();
  const { login, isAuthenticated, isLoading, user } = useAuth();

  const [form, setForm] = useState<LoginFormData>({
    email: '',
    password: '',
    rememberMe: false,
  });
  const [errors, setErrors] = useState<{
    email?: string;
    password?: string;
    general?: string;
  }>({});
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
  if (isAuthenticated && user) {
    if (user.role === 'admin') {
      router.push('/organizations');
    } else {
      router.push(redirectUrl);
    }
  }
}, [isAuthenticated, user, router, redirectUrl]);

  const validateEmail = (value: string): boolean => {
    if (!value) {
      setErrors((prev) => ({ ...prev, email: 'Введите email' }));
      return false;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
      setErrors((prev) => ({ ...prev, email: 'Введите корректный email' }));
      return false;
    }
    setErrors((prev) => ({ ...prev, email: undefined }));
    return true;
  };

  const validatePassword = (value: string): boolean => {
    if (!value) {
      setErrors((prev) => ({ ...prev, password: 'Введите пароль' }));
      return false;
    }
    if (value.length < 6) {
      setErrors((prev) => ({
        ...prev,
        password: 'Пароль должен содержать минимум 6 символов',
      }));
      return false;
    }
    setErrors((prev) => ({ ...prev, password: undefined }));
    return true;
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const { name, value, type, checked } = e.target;
    setForm((prev) => ({
      ...prev,
      [name]: type === 'checkbox' ? checked : value,
    }));
    if (errors[name as keyof typeof errors]) {
      setErrors((prev) => ({ ...prev, [name]: undefined }));
    }
    if (errors.general) {
      setErrors((prev) => ({ ...prev, general: undefined }));
    }
  };

  const handleCheckboxChange = (checked: boolean) => {
    setForm((prev) => ({ ...prev, rememberMe: checked }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    const isEmailValid = validateEmail(form.email);
    const isPasswordValid = validatePassword(form.password);

    if (!isEmailValid || !isPasswordValid) return;

    setIsSubmitting(true);
    setErrors((prev) => ({ ...prev, general: undefined }));

    try {
      await login(form.email, form.password);
    } catch (err) {
      const error = err as Error;
      setErrors((prev) => ({
        ...prev,
        general: error.message || 'Ошибка при входе. Проверьте email и пароль.',
      }));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Card className="border-border shadow-lg">
      <CardHeader className="space-y-1">
        <CardTitle className="text-xl font-semibold">
          Вход в админ-панель
        </CardTitle>
        <CardDescription>
          Введите учётные данные для доступа к системе
        </CardDescription>
      </CardHeader>

      <CardContent>
        {errors.general && (
          <Alert variant="destructive" className="mb-4">
            <Icon name="AlertCircle" className="h-4 w-4" />
            <AlertDescription>{errors.general}</AlertDescription>
          </Alert>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="email" className="text-sm font-medium">
              Email
            </Label>
            <Input
              id="email"
              name="email"
              type="email"
              placeholder="you@company.com"
              value={form.email}
              onChange={handleChange}
              disabled={isSubmitting || isLoading}
              autoComplete="email"
              className={cn(
                errors.email && 'border-destructive focus-visible:ring-destructive'
              )}
            />
            {errors.email && (
              <p className="text-sm text-destructive">{errors.email}</p>
            )}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label htmlFor="password" className="text-sm font-medium">
                Пароль
              </Label>
              <a
                href="#"
                className="text-sm text-primary hover:underline"
                onClick={(e) => {
                  e.preventDefault();
                }}
              >
                Забыли пароль?
              </a>
            </div>
            <Input
              id="password"
              name="password"
              type="password"
              placeholder="••••••••••"
              value={form.password}
              onChange={handleChange}
              disabled={isSubmitting || isLoading}
              autoComplete="current-password"
              className={cn(
                errors.password && 'border-destructive focus-visible:ring-destructive'
              )}
            />
            {errors.password && (
              <p className="text-sm text-destructive">{errors.password}</p>
            )}
          </div>

          <div className="flex items-center justify-between">
            <div className="flex items-center space-x-2">
              <Checkbox
                id="remember"
                checked={form.rememberMe}
                onCheckedChange={handleCheckboxChange}
                disabled={isSubmitting || isLoading}
              />
              <Label
                htmlFor="remember"
                className="text-sm font-normal cursor-pointer"
              >
                Запомнить меня
              </Label>
            </div>
          </div>

          <Button
            type="submit"
            className="w-full"
            disabled={isSubmitting || isLoading}
          >
            {isSubmitting || isLoading ? (
              <>
                <Icon name="Loader2" className="mr-2 h-4 w-4 animate-spin" />
                Вход...
              </>
            ) : (
              'Войти'
            )}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}