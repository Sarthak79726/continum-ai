import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { projectApi } from '../services/api';
import { queryClient, queryKeys } from '../lib/queryClient';
import { Project } from '../types';
import { useAuth } from './AuthContext';

interface ProjectContextType {
  projects: Project[];
  selectedProjectId: number | null;
  selectedProject: Project | null;
  loadingProjects: boolean;
  projectsError: string | null;
  setSelectedProjectId: (projectId: number | null) => void;
  refreshProjects: () => Promise<Project[]>;
}

const STORAGE_KEY = 'continuum_selected_project_id';

export const ProjectContext = createContext<ProjectContextType | undefined>(undefined);

export const ProjectProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const [selectedProjectId, setSelectedProjectIdState] = useState<number | null>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return saved ? Number(saved) || null : null;
    } catch {
      return null;
    }
  });

  const {
    data: projects = [],
    isLoading: loadingProjects,
    error,
    refetch,
  } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: projectApi.list,
    enabled: isAuthenticated,
    staleTime: 45_000,
  });

  const lastUrlSyncRef = useRef<string>('');

  const setSelectedProjectId = useCallback(
    (projectId: number | null) => {
      setSelectedProjectIdState(projectId);
      try {
        if (projectId) {
          localStorage.setItem(STORAGE_KEY, String(projectId));
        } else {
          localStorage.removeItem(STORAGE_KEY);
        }
      } catch {
        // ignore storage errors
      }
      if (!projectId) return;

      // Sync parameterized URL routes smoothly when user switches active project from selector
      const detailMatch = location.pathname.match(/^\/projects\/(\d+)/);
      if (detailMatch && Number(detailMatch[1]) !== projectId) {
        navigate(`/projects/${projectId}${location.search}`);
        return;
      }
      const params = new URLSearchParams(location.search);
      if (params.has('projectId') && Number(params.get('projectId')) !== projectId) {
        params.set('projectId', String(projectId));
        params.delete('employeeId');
        navigate(`${location.pathname}?${params.toString()}`, { replace: true });
      }
    },
    [location.pathname, location.search, navigate]
  );

  const refreshProjects = useCallback(async (): Promise<Project[]> => {
    if (!isAuthenticated) {
      return [];
    }
    await queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    const res = await refetch();
    return res.data || [];
  }, [isAuthenticated, refetch]);

  // Clear local selection when logging out
  useEffect(() => {
    if (!isAuthenticated) {
      setSelectedProjectIdState(null);
    }
  }, [isAuthenticated, user?.id]);

  // One-way URL -> Context sync ONLY when the URL itself changes (never fighting user dropdown choices)
  useEffect(() => {
    if (!isAuthenticated) return;
    if (projects.length === 0) {
      if (selectedProjectId !== null) setSelectedProjectIdState(null);
      return;
    }

    const urlKey = `${location.pathname}${location.search}`;
    const urlChanged = lastUrlSyncRef.current !== urlKey;
    lastUrlSyncRef.current = urlKey;

    if (urlChanged) {
      const params = new URLSearchParams(location.search);
      const paramId = Number(params.get('projectId'));
      if (paramId && projects.some((p) => p.id === paramId)) {
        setSelectedProjectIdState(paramId);
        localStorage.setItem(STORAGE_KEY, String(paramId));
        return;
      }
      const detailMatch = location.pathname.match(/^\/projects\/(\d+)/);
      if (detailMatch) {
        const routeId = Number(detailMatch[1]);
        if (routeId && projects.some((p) => p.id === routeId)) {
          setSelectedProjectIdState(routeId);
          localStorage.setItem(STORAGE_KEY, String(routeId));
          return;
        }
      }
    }

    if (!selectedProjectId || !projects.some((p) => p.id === selectedProjectId)) {
      const fallbackId = projects[0].id;
      setSelectedProjectIdState(fallbackId);
      try {
        localStorage.setItem(STORAGE_KEY, String(fallbackId));
      } catch {
        // ignore
      }
    }
  }, [isAuthenticated, projects, location.search, location.pathname, selectedProjectId]);

  const selectedProject = projects.find((p) => p.id === selectedProjectId) || null;
  const projectsError = error ? 'Failed to load workspace projects.' : null;

  return (
    <ProjectContext.Provider
      value={{
        projects,
        selectedProjectId,
        selectedProject,
        loadingProjects,
        projectsError,
        setSelectedProjectId,
        refreshProjects,
      }}
    >
      {children}
    </ProjectContext.Provider>
  );
};

export const useProject = (): ProjectContextType => {
  const ctx = useContext(ProjectContext);
  if (!ctx) {
    throw new Error('useProject must be used within a ProjectProvider');
  }
  return ctx;
};
