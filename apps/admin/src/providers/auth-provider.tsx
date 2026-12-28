'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { useRouter } from 'next/navigation';
import { authService, type UserResponse } from '@/features/auth/api/auth-service';
import { getTenantId } from '@/shared/utils/tenant';

export type AuthUser = UserResponse & {
  customer_id: string;
  role: 'admin' | 'manager';
};

interface AuthState {
  user: AuthUser | null;
  isAuthenticated: boolean;
  isLoading: boolean;
}

interface AuthContextValue extends AuthState {
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  isAdmin: boolean;
  isManager: boolean;
  hasRole: (role: 'admin' | 'manager') => boolean;
  getCustomerId: () => string | null;
  capabilities: string[];
  hasCapability: (capability: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [state, setState] = useState<AuthState>({
    user: null,
    isAuthenticated: false,
    isLoading: true,
  });

  const checkAuth = useCallback(async () => {
    const isAuth = authService.isAuthenticated();
    if (!isAuth) {
      setState({ user: null, isAuthenticated: false, isLoading: false });
      return;
    }

    try {
      const userData = authService.getUserData();
      // Сессии, сохранённые до появления capabilities в /auth/me, не
      // содержат этого поля — обновляем профиль через /auth/me.
      if (userData && Array.isArray(userData.capabilities)) {
        setState({
          user: userData as AuthUser,
          isAuthenticated: true,
          isLoading: false,
        });
        return;
      }

      try {
        const profile = await authService.getCurrentUser();
        const decoded = authService.getDecodedToken();
        const refreshedUser: AuthUser = {
          ...profile,
          customer_id: decoded?.customer_id || '',
          role: decoded?.role || 'manager',
          capabilities: profile.capabilities ?? [],
        };
        authService.setUserData(refreshedUser);
        setState({
          user: refreshedUser,
          isAuthenticated: true,
          isLoading: false,
        });
      } catch (error) {
        console.error('Failed to get user data:', error);
        authService.logout();
        setState({ user: null, isAuthenticated: false, isLoading: false });
      }
    } catch (error) {
      console.error('Auth check error:', error);
      authService.logout();
      setState({ user: null, isAuthenticated: false, isLoading: false });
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

  const login = useCallback(
    async (email: string, password: string) => {
      setState((prev) => ({ ...prev, isLoading: true }));
      try {
        const userData = await authService.login(email, password);
        setState({
          user: userData as AuthUser,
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
    },
    [router],
  );

  const logout = useCallback(() => {
    authService.logout();
    setState({ user: null, isAuthenticated: false, isLoading: false });
    router.push('/login');
  }, [router]);

  const user = state.user;
  const isAdmin = user?.role === 'admin';
  const isManager = user?.role === 'manager';
  const capabilities = useMemo(() => user?.capabilities ?? [], [user]);

  const hasRole = useCallback(
    (role: 'admin' | 'manager') => user?.role === role,
    [user],
  );

  const getCustomerId = useCallback(
    () => getTenantId() || user?.customer_id || null,
    [user],
  );

  const hasCapability = useCallback(
    (capability: string) => capabilities.includes(capability),
    [capabilities],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isAuthenticated: state.isAuthenticated,
      isLoading: state.isLoading,
      login,
      logout,
      isAdmin,
      isManager,
      hasRole,
      getCustomerId,
      capabilities,
      hasCapability,
    }),
    [
      user,
      state.isAuthenticated,
      state.isLoading,
      login,
      logout,
      isAdmin,
      isManager,
      hasRole,
      getCustomerId,
      capabilities,
      hasCapability,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
