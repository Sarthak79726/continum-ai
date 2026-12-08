import React from 'react';

interface BadgeProps {
  variant?:
    | 'verified'
    | 'ai_inferred'
    | 'needs_review'
    | 'pending_review'
    | 'conflicting'
    | 'unverified'
    | 'completed'
    | 'active'
    | 'synced'
    | 'partial'
    | 'in_progress'
    | 'pending'
    | 'blocked'
    | 'critical'
    | 'high'
    | 'medium'
    | 'low'
    | 'approved'
    | 'rejected'
    | 'failed'
    | 'rate_limited'
    | 'auth_failed'
    | 'not_connected'
    | 'draft'
    | 'default';
  children: React.ReactNode;
  className?: string;
  surface?: 'light' | 'dark';
}

export const Badge: React.FC<BadgeProps> = ({ variant = 'default', children, className = '', surface = 'light' }) => {
  const getStyles = () => {
    const isDark = surface === 'dark';
    switch (variant) {
      case 'verified':
      case 'completed':
      case 'approved':
      case 'synced':
        return isDark
          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
          : 'bg-emerald-50 text-emerald-800 border-emerald-200';
      case 'active':
      case 'in_progress':
        return isDark
          ? 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30'
          : 'bg-cyan-50 text-cyan-800 border-cyan-200';
      case 'ai_inferred':
        return isDark
          ? 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30'
          : 'bg-indigo-50 text-indigo-800 border-indigo-200';
      case 'needs_review':
      case 'pending_review':
      case 'pending':
      case 'partial':
      case 'medium':
      case 'rate_limited':
        return isDark
          ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
          : 'bg-amber-50 text-amber-800 border-amber-200';
      case 'conflicting':
      case 'critical':
      case 'rejected':
      case 'blocked':
      case 'failed':
      case 'auth_failed':
        return isDark
          ? 'bg-rose-500/15 text-rose-300 border-rose-500/30'
          : 'bg-rose-50 text-rose-800 border-rose-200';
      case 'high':
        return isDark
          ? 'bg-orange-500/15 text-orange-300 border-orange-500/30'
          : 'bg-orange-50 text-orange-800 border-orange-200';
      case 'low':
      case 'unverified':
      case 'not_connected':
      case 'draft':
      default:
        return isDark
          ? 'bg-slate-800 text-slate-200 border-slate-700'
          : 'bg-slate-100 text-slate-800 border-slate-200';
    }
  };

  return (
    <span
      className={`inline-flex items-center whitespace-nowrap px-2 py-0.5 rounded-full text-xs font-medium border ${getStyles()} ${className}`}
    >
      {children}
    </span>
  );
};

