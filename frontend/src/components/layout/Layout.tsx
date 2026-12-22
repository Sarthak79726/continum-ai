import React, { Suspense, useState, useEffect, useRef } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Sidebar } from './Sidebar';
import { Navbar } from './Navbar';
import { PageSkeletonFallback } from '../common/Skeleton';
import { BrandLogo } from '../common/BrandLogo';
import { warmIdleRouteChunks } from '../../lib/queryClient';

export const PageLoadingFallback: React.FC = () => <PageSkeletonFallback />;

export const Layout: React.FC = () => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('continuum_sidebar_collapsed') === 'true';
    } catch {
      return false;
    }
  });
  const mainRef = useRef<HTMLElement>(null);
  const location = useLocation();

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('continuum_sidebar_collapsed', String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  };

  // Scroll to top when route pathname changes (instantaneous without animation lag)
  useEffect(() => {
    if (mainRef.current) {
      mainRef.current.scrollTop = 0;
    }
  }, [location.pathname]);

  useEffect(() => {
    warmIdleRouteChunks();
  }, []);

  return (
    <div className="flex h-screen bg-slate-50 text-slate-900 overflow-hidden">
      <Sidebar
        mobileOpen={mobileMenuOpen}
        collapsed={collapsed}
        onToggleCollapse={toggleCollapsed}
        onClose={() => setMobileMenuOpen(false)}
      />
      <div className="flex-1 flex flex-col min-w-0 h-full overflow-hidden">
        <Navbar onToggleSidebar={() => setMobileMenuOpen((prev) => !prev)} />
        <main ref={mainRef} className="flex-1 flex flex-col overflow-y-auto overflow-x-hidden p-4 sm:p-6 md:p-8">
          <div className="max-w-7xl w-full mx-auto flex-1">
            <Suspense fallback={<PageSkeletonFallback />}>
              <Outlet />
            </Suspense>
          </div>
          <footer className="max-w-7xl w-full mx-auto mt-10 pt-4 border-t border-slate-200/80 flex flex-col sm:flex-row items-center justify-between gap-2 text-[11px] text-slate-500">
            <BrandLogo variant="compact" theme="light" size="xs" showTagline={false} to="/" />
            <span>People Change. Knowledge Continues. — Evidence-Grounded Institutional Continuity</span>
          </footer>
        </main>
      </div>
    </div>
  );
};
