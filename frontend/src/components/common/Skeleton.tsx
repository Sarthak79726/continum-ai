import React from 'react';

export const SkeletonBlock: React.FC<{ className?: string }> = ({ className = 'h-4 w-full' }) => (
  <div className={`animate-pulse rounded-md bg-slate-200/80 ${className}`} aria-hidden="true" />
);

export const SkeletonCardGrid: React.FC<{ count?: number; columns?: string }> = ({
  count = 6,
  columns = 'grid-cols-1 md:grid-cols-2 lg:grid-cols-3',
}) => (
  <div className={`grid ${columns} gap-4`} role="status" aria-label="Loading cards">
    {Array.from({ length: count }).map((_, idx) => (
      <div key={idx} className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
        <div className="flex items-center justify-between gap-3">
          <SkeletonBlock className="h-5 w-2/3" />
          <SkeletonBlock className="h-5 w-16 rounded-full" />
        </div>
        <SkeletonBlock className="h-3.5 w-full" />
        <SkeletonBlock className="h-3.5 w-4/5" />
        <div className="pt-2 flex items-center gap-3">
          <SkeletonBlock className="h-6 w-20" />
          <SkeletonBlock className="h-6 w-20" />
        </div>
      </div>
    ))}
  </div>
);

export const SkeletonTable: React.FC<{ rows?: number; cols?: number }> = ({ rows = 5, cols = 5 }) => (
  <div className="bg-white rounded-xl border border-slate-200 overflow-hidden" role="status" aria-label="Loading table">
    <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center gap-4">
      {Array.from({ length: cols }).map((_, idx) => (
        <SkeletonBlock key={idx} className="h-3.5 flex-1" />
      ))}
    </div>
    <div className="divide-y divide-slate-100">
      {Array.from({ length: rows }).map((_, rIdx) => (
        <div key={rIdx} className="px-4 py-3.5 flex items-center gap-4">
          {Array.from({ length: cols }).map((_, cIdx) => (
            <SkeletonBlock key={cIdx} className={`h-4 flex-1 ${cIdx === 0 ? 'max-w-[220px]' : ''}`} />
          ))}
        </div>
      ))}
    </div>
  </div>
);

export const SkeletonDashboard: React.FC = () => (
  <div className="space-y-6" role="status" aria-label="Loading dashboard">
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div className="space-y-2">
        <SkeletonBlock className="h-7 w-64" />
        <SkeletonBlock className="h-4 w-96 max-w-full" />
      </div>
      <div className="flex gap-2">
        <SkeletonBlock className="h-9 w-32 rounded-lg" />
        <SkeletonBlock className="h-9 w-32 rounded-lg" />
      </div>
    </div>
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      {Array.from({ length: 8 }).map((_, idx) => (
        <div key={idx} className="bg-white rounded-xl border border-slate-200 p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <SkeletonBlock className="h-3.5 w-28" />
            <SkeletonBlock className="h-6 w-6 rounded-md" />
          </div>
          <SkeletonBlock className="h-7 w-16" />
          <SkeletonBlock className="h-3 w-36" />
        </div>
      ))}
    </div>
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <SkeletonBlock className="h-64 w-full rounded-xl" />
      <SkeletonBlock className="h-64 w-full rounded-xl" />
    </div>
  </div>
);

export const SkeletonPassport: React.FC = () => (
  <div className="space-y-5" role="status" aria-label="Loading employee profile">
    <div className="bg-white rounded-xl border border-slate-200 p-6 flex flex-col sm:flex-row gap-4 justify-between">
      <div className="space-y-2.5 flex-1">
        <SkeletonBlock className="h-6 w-56" />
        <SkeletonBlock className="h-4 w-80 max-w-full" />
        <SkeletonBlock className="h-4 w-64" />
      </div>
      <div className="flex gap-2">
        <SkeletonBlock className="h-9 w-36 rounded-lg" />
        <SkeletonBlock className="h-9 w-40 rounded-lg" />
      </div>
    </div>
    <SkeletonCardGrid count={3} columns="grid-cols-1 md:grid-cols-3" />
    <SkeletonTable rows={4} cols={4} />
  </div>
);

export const SkeletonGraph: React.FC = () => (
  <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4" role="status" aria-label="Loading knowledge graph">
    <div className="flex flex-wrap gap-2">
      {Array.from({ length: 6 }).map((_, idx) => (
        <SkeletonBlock key={idx} className="h-8 w-28 rounded-lg" />
      ))}
    </div>
    <SkeletonBlock className="h-[480px] w-full rounded-xl" />
  </div>
);

export const PageSkeletonFallback: React.FC = () => (
  <div className="space-y-5 py-2 animate-fadeIn" role="status" aria-label="Loading module">
    <div className="flex items-center justify-between gap-4">
      <div className="space-y-2">
        <SkeletonBlock className="h-6 w-52" />
        <SkeletonBlock className="h-4 w-80 max-w-full" />
      </div>
      <SkeletonBlock className="h-9 w-32 rounded-lg" />
    </div>
    <SkeletonCardGrid count={3} columns="grid-cols-1 md:grid-cols-3" />
    <SkeletonTable rows={4} cols={4} />
  </div>
);
