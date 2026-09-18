'use client';

import { useState, useEffect, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import { authService, type UserResponse } from '../api/auth-service';
import { getTenantId } from '@/shared/utils/tenant';

interface AuthState {
  user: (UserResponse & { customer_id: string; role: 'admin' | 'manager' }) | null;
  isAuthenticated: boolean;
  isLoading: boolean;
}

export function useAuth() {
  const router = useRouter();
  const [state, setState] = useState<AuthState>({
    user: null,
    isAuthenticated: false,
    isLoading: true,
  });

  const checkAuth = useCallback(async () => {
    const isAuth = authService.isAuthenticated();
    if (isAuth) {
      try {
        const userData = authService.getUserData();
        // Сессии, сохранённые ДО появления capabilities в /auth/me, не
        // содержат этого поля — Array.isArray подстраховывает и от
        // undefined (старый формат), и от повреждённых данных в
        // localStorage. Такому кэшу не доверяем и принудительно
        // обновляем профиль через /auth/me (source of truth), иначе
        // Manager молча теряет доступ к разрешённым разделам UI после
        // выкладки этого PR — вплоть до повторного логина.
        if (userData && Array.isArray(userData.capabilities)) {
          setState({
            user: userData,
            isAuthenticated: true,
            isLoading: false,
          });
          return;
        }

        try {
          const profile = await authService.getCurrentUser();
          const decoded = authService.getDecodedToken();
          const refreshedUser = {
            ...profile,
            customer_id: decoded?.customer_id || '',
            role: decoded?.role || 'manager',
            capabilities: profile.capabilities ?? [],
          };
          // Сохраняем сразу — иначе self-heal повторялся бы на каждом
          // маунте до следующего logout/login.
          authService.setUserData(refreshedUser);
          setState({
            user: refreshedUser,
            isAuthenticated: true,
            isLoading: false,
          });
        } catch (error) {
          console.error('Failed to get user data:', error);
          authService.logout();
          setState({
            user: null,
            isAuthenticated: false,
            isLoading: false,
          });
        }
      } catch (error) {
        console.error('Auth check error:', error);
        authService.logout();
        setState({
          user: null,
          isAuthenticated: false,
          isLoading: false,
        });
      }
    } else {
      setState({
        user: null,
        isAuthenticated: false,
        isLoading: false,
      });
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);
  
  useEffect(() => {
    const interval = setInterval(() => {
      if (authService.getToken() && !authService.isAuthenticated()) {
        authService.logout();
        setState({ user: null, isAuthenticated: false, isLoading: false });
        router.push('/login');
      }
    }, 15000);

    return () => clearInterval(interval);
  }, [router]);

  const login = async (email: string, password: string) => {
    setState((prev) => ({ ...prev, isLoading: true }));
    try {
      const userData = await authService.login(email, password);
      setState({
        user: userData,
        isAuthenticated: true,
        isLoading: false,
      });
      if (userData.role === 'admin') {
        router.push('/organizations');
      } else {
        router.push('/dashboard');
      }
    } catch (error) {
      setState((prev) => ({ ...prev, isLoading: false }));
      throw error;
    }
  };

  const logout = useCallback(() => {
    authService.logout();
    setState({
      user: null,
      isAuthenticated: false,
      isLoading: false,
    });
    router.push('/login');
  }, [router]);

  return {
    user: state.user,
    isAuthenticated: state.isAuthenticated,
    isLoading: state.isLoading,
    login,
    logout,
    isAdmin: state.user?.role === 'admin',
    isManager: state.user?.role === 'manager',
    hasRole: (role: 'admin' | 'manager') => state.user?.role === role,
    getCustomerId: () => getTenantId() || state.user?.customer_id || null,
    /**
     * Возможности текущего пользователя (см. Capability на backend).
     * Используются ТОЛЬКО для UI: скрытие пунктов меню, недоступные
     * действия. Backend всегда проверяет права заново — эти данные
     * нельзя рассматривать как механизм защиты.
     */
    capabilities: state.user?.capabilities ?? [],
    hasCapability: (capability: string) =>
      (state.user?.capabilities ?? []).includes(capability),
  };
}