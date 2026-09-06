import { apiClient } from '@/api/client';
import { setTenantId, clearTenantId } from '@/shared/utils/tenant';

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface UserResponse {
  id: string;
  customer_id: string;
  email: string;
  role: 'admin' | 'manager';
  /**
   * Возможности роли пользователя, вычисленные на backend
   * (см. app.core.capabilities на backend). Используются на frontend
   * ТОЛЬКО для построения интерфейса (скрытие пунктов меню,
   * недоступные действия) — реальная проверка прав на любое действие
   * всегда выполняется на backend заново.
   */
  capabilities: string[];
}

export interface DecodedToken {
  sub: string;
  customer_id: string;
  role: 'admin' | 'manager';
  exp: number;
  iat: number;
}

class AuthService {
  private tokenKey = 'access_token';
  private userKey = 'user_data';

  async login(email: string, password: string): Promise<UserResponse> {
    const formData = new URLSearchParams();
    formData.append('username', email);
    formData.append('password', password);

    const response = await apiClient<TokenResponse>('/auth/login', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: formData,
    });

    const { access_token } = response;
    this.setToken(access_token);

    const decoded = this.decodeToken(access_token);
    
    if (decoded.customer_id) {
      setTenantId(decoded.customer_id);
    }

    const userProfile = await this.getCurrentUser();

    const userData = {
      ...userProfile,
      customer_id: decoded.customer_id,
      role: decoded.role,
      capabilities: userProfile.capabilities ?? [],
    };
    this.setUserData(userData);

    return userData;
  }

  async getCurrentUser(): Promise<UserResponse> {
    return apiClient<UserResponse>('/auth/me');
  }

  decodeToken(token: string): DecodedToken {
    try {
      const base64Url = token.split('.')[1];
      const base64 = base64Url.replace(/-/g, '+').replace(/_/g, '/');
      const jsonPayload = decodeURIComponent(
        atob(base64)
          .split('')
          .map((c) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
          .join('')
      );
      return JSON.parse(jsonPayload) as DecodedToken;
    } catch {
      throw new Error('Invalid token');
    }
  }

  getDecodedToken(): DecodedToken | null {
    const token = this.getToken();
    if (!token) return null;
    try {
      return this.decodeToken(token);
    } catch {
      return null;
    }
  }

  private setToken(token: string): void {
    if (typeof window === 'undefined') return;
    localStorage.setItem(this.tokenKey, token);
  }

  getToken(): string | null {
    if (typeof window === 'undefined') return null;
    return localStorage.getItem(this.tokenKey);
  }

  private setUserData(user: UserResponse): void {
    if (typeof window === 'undefined') return;
    localStorage.setItem(this.userKey, JSON.stringify(user));
  }

  getUserData(): UserResponse | null {
    if (typeof window === 'undefined') return null;
    const data = localStorage.getItem(this.userKey);
    if (data) {
      try {
        return JSON.parse(data) as UserResponse;
      } catch {
        return null;
      }
    }
    return null;
  }

  isAuthenticated(): boolean {
    const token = this.getToken();
    if (!token) return false;

    try {
      const decoded = this.decodeToken(token);
      const currentTime = Math.floor(Date.now() / 1000);
      return decoded.exp > currentTime;
    } catch {
      return false;
    }
  }

  logout(): void {
    if (typeof window === 'undefined') return;
    localStorage.removeItem(this.tokenKey);
    localStorage.removeItem(this.userKey);
    clearTenantId();
  }
}

export const authService = new AuthService();