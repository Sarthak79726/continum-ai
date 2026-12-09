import React, { useId } from 'react';
import { Link } from 'react-router-dom';

export interface BrandLogoProps {
  variant?: 'full' | 'icon' | 'compact' | 'wordmark';
  theme?: 'light' | 'dark';
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl';
  showTagline?: boolean;
  animateNodes?: boolean;
  to?: string;
  className?: string;
  alt?: string;
}

const SIZE_HEIGHT_MAP: Record<NonNullable<BrandLogoProps['size']>, { icon: string; full: string; title: string; tag: string; gap: string }> = {
  xs: { icon: 'h-5 w-5', full: 'h-6', title: 'text-xs', tag: 'text-[9px]', gap: 'gap-1.5' },
  sm: { icon: 'h-7 w-7', full: 'h-8', title: 'text-sm', tag: 'text-[9px]', gap: 'gap-2' },
  md: { icon: 'h-9 w-9', full: 'h-10', title: 'text-base', tag: 'text-[10px]', gap: 'gap-2.5' },
  lg: { icon: 'h-12 w-12', full: 'h-14', title: 'text-xl', tag: 'text-xs', gap: 'gap-3' },
  xl: { icon: 'h-14 w-14', full: 'h-16', title: 'text-2xl', tag: 'text-xs', gap: 'gap-3.5' },
};

export const ContinuumSymbol: React.FC<{
  theme?: 'light' | 'dark';
  className?: string;
  animateNodes?: boolean;
  label?: string;
}> = ({ theme = 'dark', className = 'w-8 h-8', animateNodes = false, label = 'Continuum AI symbol' }) => {
  const uid = useId().replace(/:/g, '');
  const arcGradId = `cArc-${uid}`;
  const loopGradId = `tLoop-${uid}`;

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 140 120"
      className={className}
      role="img"
      aria-label={label}
    >
      <defs>
        <linearGradient id={arcGradId} x1="15%" y1="10%" x2="75%" y2="95%">
          {theme === 'dark' ? (
            <>
              <stop offset="0%" stopColor="#E2E8F0" />
              <stop offset="55%" stopColor="#5EEAD4" />
              <stop offset="100%" stopColor="#00B8A9" />
            </>
          ) : (
            <>
              <stop offset="0%" stopColor="#102A3A" />
              <stop offset="65%" stopColor="#124658" />
              <stop offset="100%" stopColor="#009E98" />
            </>
          )}
        </linearGradient>
        <linearGradient id={loopGradId} x1="0%" y1="30%" x2="100%" y2="70%">
          <stop offset="0%" stopColor="#009E98" />
          <stop offset="100%" stopColor="#00B8A9" />
        </linearGradient>
      </defs>

      <path
        d="M 88 26 A 42 42 0 1 0 88 94"
        fill="none"
        stroke={`url(#${arcGradId})`}
        strokeWidth="15.5"
        strokeLinecap="round"
      />
      <path
        d="M 42 56 Q 58 63 72 60"
        fill="none"
        stroke={`url(#${loopGradId})`}
        strokeWidth="10.5"
        strokeLinecap="round"
      />
      <path
        d="M 72 60 C 84 36, 118 36, 120 60 C 122 84, 84 84, 72 60 Z"
        fill="none"
        stroke={`url(#${loopGradId})`}
        strokeWidth="10.5"
        strokeLinejoin="round"
      />

      <g className={animateNodes ? 'animate-pulse' : ''}>
        <circle cx="40" cy="56" r="10.5" fill="#009E98" />
        <circle cx="40" cy="56" r="4.6" fill="#FFFFFF" />

        <circle cx="72" cy="60" r="10.5" fill="#00A8A0" />
        <circle cx="72" cy="60" r="4.6" fill="#FFFFFF" />

        <circle cx="118" cy="60" r="10.5" fill="#00B8A9" />
        <circle cx="118" cy="60" r="4.6" fill="#FFFFFF" />
      </g>
    </svg>
  );
};

export const BrandLogo: React.FC<BrandLogoProps> = ({
  variant = 'full',
  theme = 'dark',
  size = 'md',
  showTagline = variant === 'full',
  animateNodes = false,
  to,
  className = '',
  alt = 'Continuum AI — People Change. Knowledge Continues.',
}) => {
  const s = SIZE_HEIGHT_MAP[size];
  const isDark = theme === 'dark';
  const wordColor = isDark ? 'text-white' : 'text-[var(--brand-navy)]';
  const aiColor = isDark ? 'text-[#00B8A9]' : 'text-[var(--brand-teal)]';
  const tagColor = isDark ? 'text-slate-300' : 'text-slate-600';
  const dividerColor = isDark ? 'bg-slate-700' : 'bg-slate-300';

  const content =
    variant === 'icon' ? (
      <ContinuumSymbol theme={theme} className={`${s.icon} shrink-0`} animateNodes={animateNodes} label={alt} />
    ) : variant === 'wordmark' ? (
      <div className="flex flex-col leading-none">
        <span className={`font-extrabold tracking-tight ${s.title} ${wordColor}`}>
          Continuum <span className={aiColor}>AI</span>
        </span>
        {showTagline && (
          <span className={`${s.tag} ${tagColor} font-medium mt-0.5 whitespace-nowrap`}>
            People Change. Knowledge Continues.
          </span>
        )}
      </div>
    ) : (
      <div className={`inline-flex items-center ${s.gap} select-none`}>
        <ContinuumSymbol theme={theme} className={`${s.icon} shrink-0`} animateNodes={animateNodes} label={alt} />
        {variant === 'full' && <div className={`w-px self-stretch my-1 ${dividerColor} shrink-0`} aria-hidden="true" />}
        <div className="flex flex-col leading-none min-w-0">
          <span className={`font-extrabold tracking-tight ${s.title} ${wordColor} whitespace-nowrap`}>
            Continuum <span className={aiColor}>AI</span>
          </span>
          {showTagline && (
            <span className={`${s.tag} ${tagColor} font-medium mt-0.5 truncate`}>
              People Change. Knowledge Continues.
            </span>
          )}
        </div>
      </div>
    );

  if (to) {
    return (
      <Link
        to={to}
        className={`inline-flex items-center focus:outline-hidden focus-visible:ring-2 focus-visible:ring-[#009E98] rounded-lg transition-opacity hover:opacity-90 ${className}`}
        aria-label={alt}
      >
        {content}
      </Link>
    );
  }

  return <div className={`inline-flex items-center ${className}`}>{content}</div>;
};
