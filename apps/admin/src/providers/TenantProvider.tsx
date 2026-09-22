'use client';

import { createContext, useContext, useState, useEffect, useCallback, useMemo, ReactNode } from 'react';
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
  const [currentTenantId, setCurrentTenantId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const { user, isAdmin } = useAuth();
  const router = useRouter();

  useEffect(() => {
    const initTenant = () => {
      const savedTenantId = getTenantId();

      if (savedTenantId) {
        setCurrentTenantId(savedTenantId);
      } else if (!isAdmin && user?.customer_id) {
        const tenantId = user.customer_id.toString();
        if (tenantId) {
          setTenantId(tenantId);
          setCurrentTenantId(tenantId);
        }
      }
      setIsLoading(false);
    };

    if (user !== undefined) {
      initTenant();
    }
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

  const contextValue = useMemo(
    () => ({ currentTenantId, setCurrentTenant, clearTenant, isLoading }),
    [currentTenantId, setCurrentTenant, clearTenant, isLoading]
  );

  return (
    <TenantContext.Provider value={contextValue}>
      {children}
    </TenantContext.Provider>
  );
}

export function useTenant() {
  const context = useContext(TenantContext);
  if (context === undefined) {
    throw new Error('useTenant must be used within a TenantProvider');
  }
  return context;
}