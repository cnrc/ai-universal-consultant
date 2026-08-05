const TENANT_STORAGE_KEY = 'currentOrgId';

export function getTenantId(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(TENANT_STORAGE_KEY);
}

export function setTenantId(tenantId: string): void {
  if (typeof window === 'undefined') return;
  localStorage.setItem(TENANT_STORAGE_KEY, tenantId);
}

export function clearTenantId(): void {
  if (typeof window === 'undefined') return;
  localStorage.removeItem(TENANT_STORAGE_KEY);
}

import { useState, useEffect } from 'react';

export function useTenantId(): string | null {
  const [tenantId, setTenantId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    return localStorage.getItem(TENANT_STORAGE_KEY);
  });

  useEffect(() => {
    const handleStorageChange = () => {
      setTenantId(localStorage.getItem(TENANT_STORAGE_KEY));
    };
    
    window.addEventListener('storage', handleStorageChange);
    
    return () => {
      window.removeEventListener('storage', handleStorageChange);
    };
  }, []);

  return tenantId;
}