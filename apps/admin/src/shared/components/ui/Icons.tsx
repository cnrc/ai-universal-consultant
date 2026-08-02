'use client';

import {
  LayoutDashboard,
  Building2,
  Bot,
  Cpu,
  FileText,
  Database,
  Tag,
  Code2,
  MessageSquare,
  Settings,
  ChartBar,
  LogOut,
  User,
  Plus,
  Search,
  Trash2,
  Edit,
  Copy,
  Globe,
  Key,
  Users,
  Clock,
  ArrowUp,
  ArrowDown,
  X,
  Check,
  Lock,
  Loader2,
  AlertCircle,
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Menu,
  TrendingUp,
  ShoppingBag,
  ArrowRight,
  Upload,
  RefreshCw
} from 'lucide-react';
import { cn } from '@/shared/lib/utils';

export const Icons = {
  LayoutDashboard,
  Building2,
  Bot,
  Cpu,
  FileText,
  Database,
  Tag,
  Code2,
  MessageSquare,
  Settings,
  ChartBar,
  LogOut,
  User,
  Plus,
  Search,
  Trash2,
  Edit,
  Copy,
  Globe,
  Key,
  Users,
  Clock,
  ArrowUp,
  ArrowDown,
  X,
  Check,
  Lock,
  Loader2,
  AlertCircle,
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Menu,
  TrendingUp,
  ShoppingBag,
  ArrowRight,
  Upload,
  RefreshCw
};

export type IconName = keyof typeof Icons;

interface IconProps {
  name: IconName;
  size?: number;
  className?: string;
}

export function Icon({ name, size = 17, className }: IconProps) {
  const IconComponent = Icons[name];

  if (!IconComponent) {
    console.warn(`Icon "${name}" not found`);
    return null;
  }

  return <IconComponent size={size} className={cn('shrink-0', className)} />;
}