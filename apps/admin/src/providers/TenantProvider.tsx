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
import { useAuth } from '@/features/auth/hooks/use-auth';
import { getTenantId, setTenantId, clearTenantId } from '@/shared/utils/tenant';

interface TenantContextType {
  currentTenantId: string | null;
  setCurrentTenant: (tenantId: string | null) => void;
  clearTenant: () => void;
  isLoading: boolean;
}

const TenantContext = createContext<TenantContextType | undefined>(undefined);

export function TenantProvider({ children }: { children: ReactNode }) {
  const [currentTenantId, setCurrentTenantId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    return getTenantId();
  });
  const [isLoading, setIsLoading] = useState(true);
  const { user, isAdmin } = useAuth();
  const router = useRouter();

  useEffect(() => {
    const savedTenantId = getTenantId();

    if (!user) {
      if (!savedTenantId) setCurrentTenantId(null);
      setIsLoading(false);
      return;
    }

    // Manager всегда работает только в своей организации, даже если в
    // localStorage остался tenant от предыдущей сессии.
    if (!isAdmin && user.customer_id) {
      const tenantId = String(user.customer_id);
      if (savedTenantId !== tenantId) {
        setTenantId(tenantId);
      }
      setCurrentTenantId(tenantId);
    } else if (savedTenantId) {
      setCurrentTenantId(savedTenantId);
    } else if (isAdmin) {
      setCurrentTenantId(null);
    }

    setIsLoading(false);
  }, [user, isAdmin]);

  const setCurrentTenant = useCallback((tenantId: string | null) => {
    if (tenantId) {
      setTenantId(tenantId);
    } else {
      clearTenantId();
    }
    setCurrentTenantId(tenantId);
  }, []);

  const clearTenant = useCallback(() => {
    clearTenantId();
    setCurrentTenantId(null);
    router.push('/organizations');
  }, [router]);

  const value = useMemo<TenantContextType>(
    () => ({ currentTenantId, setCurrentTenant, clearTenant, isLoading }),
    [currentTenantId, setCurrentTenant, clearTenant, isLoading],
  );

  return <TenantContext.Provider value={value}>{children}</TenantContext.Provider>;
}

export function useTenant() {
  const context = useContext(TenantContext);
  if (context === undefined) {
    throw new Error('useTenant must be used within a TenantProvider');
  }
  return context;
}
