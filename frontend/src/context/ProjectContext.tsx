import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { projectApi } from '../services/api';
import { Project } from '../types';
import { useAuth } from './AuthContext';

interface ProjectContextType {
  projects: Project[];
  selectedProjectId: number | null;
  selectedProject: Project | null;
  loadingProjects: boolean;
  setSelectedProjectId: (projectId: number | null) => void;
  refreshProjects: () => Promise<Project[]>;
}

const STORAGE_KEY = 'continuum_selected_project_id';

const ProjectContext = createContext<ProjectContextType | undefined>(undefined);

export const ProjectProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, user } = useAuth();
  const location = useLocation();
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectIdState] = useState<number | null>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return saved ? Number(saved) || null : null;
    } catch {
      return null;
    }
  });
  const [loadingProjects, setLoadingProjects] = useState(false);

  const setSelectedProjectId = useCallback((projectId: number | null) => {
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
  }, []);

  const refreshProjects = useCallback(async (): Promise<Project[]> => {
    if (!isAuthenticated) {
      setProjects([]);
      return [];
    }
    try {
      setLoadingProjects(true);
      const data = await projectApi.list();
      setProjects(data);
      return data;
    } catch {
      return [];
    } finally {
      setLoadingProjects(false);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    if (!isAuthenticated) {
      setProjects([]);
      setSelectedProjectIdState(null);
      return;
    }
    refreshProjects();
  }, [isAuthenticated, user?.id, refreshProjects]);

  // Sync from URL ?projectId= or fall back to valid stored/first project
  useEffect(() => {
    if (projects.length === 0) return;

    const params = new URLSearchParams(location.search);
    const paramId = Number(params.get('projectId'));
    if (paramId && projects.some((p) => p.id === paramId)) {
      if (selectedProjectId !== paramId) {
        setSelectedProjectId(paramId);
      }
      return;
    }

    const detailMatch = location.pathname.match(/^\/projects\/(\d+)/);
    if (detailMatch) {
      const routeId = Number(detailMatch[1]);
      if (routeId && projects.some((p) => p.id === routeId) && selectedProjectId !== routeId) {
        setSelectedProjectId(routeId);
        return;
      }
    }

    if (!selectedProjectId || !projects.some((p) => p.id === selectedProjectId)) {
      setSelectedProjectId(projects[0].id);
    }
  }, [projects, location.search, location.pathname, selectedProjectId, setSelectedProjectId]);

  const selectedProject = projects.find((p) => p.id === selectedProjectId) || null;

  return (
    <ProjectContext.Provider
      value={{
        projects,
        selectedProjectId,
        selectedProject,
        loadingProjects,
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
