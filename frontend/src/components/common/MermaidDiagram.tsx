import React, { useEffect, useId, useRef, useState } from 'react';
import { Code2, Eye, GitBranch } from 'lucide-react';

interface MermaidDiagramProps {
  code: string;
}

const SUPPORTED_MERMAID_HEADERS =
  /^(?:flowchart|graph|sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|gantt|pie|journey)\b/i;

/**
 * Strips potentially unsafe script/handler content from rendered SVG markup
 * and attaches the sanitized `<svg>` element into `container`.
 */
function attachSanitizedSvg(container: HTMLElement, rawSvg: string): boolean {
  if (typeof DOMParser === 'undefined') return false;
  try {
    const parser = new DOMParser();
    const parsed = parser.parseFromString(rawSvg, 'image/svg+xml');
    const svgEl = parsed.querySelector('svg');
    if (!svgEl || parsed.querySelector('parsererror')) {
      return false;
    }

    svgEl.querySelectorAll('script, iframe, object, embed').forEach((node) => node.remove());
    svgEl.querySelectorAll('*').forEach((el) => {
      for (const attr of Array.from(el.attributes)) {
        const name = attr.name.toLowerCase();
        const val = attr.value.trim().toLowerCase();
        if (name.startsWith('on')) {
          el.removeAttribute(attr.name);
        } else if ((name === 'href' || name === 'xlink:href') && val.startsWith('javascript:')) {
          el.removeAttribute(attr.name);
        }
      }
    });

    svgEl.setAttribute('class', 'max-w-full h-auto mx-auto');
    container.replaceChildren(document.importNode(svgEl, true));
    return true;
  } catch {
    return false;
  }
}

export const MermaidDiagram: React.FC<MermaidDiagramProps> = ({ code }) => {
  const reactId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const svgHostRef = useRef<HTMLDivElement | null>(null);
  const [renderedOk, setRenderedOk] = useState(false);
  const [renderFailed, setRenderFailed] = useState(false);
  const [showSource, setShowSource] = useState(false);

  const trimmedCode = (code || '').trim();
  const isSupportedHeader = SUPPORTED_MERMAID_HEADERS.test(trimmedCode);

  useEffect(() => {
    let cancelled = false;
    setRenderedOk(false);
    setRenderFailed(false);

    if (!trimmedCode || !isSupportedHeader) {
      setRenderFailed(true);
      return;
    }

    (async () => {
      try {
        const mermaidMod = await import('mermaid');
        const mermaid = mermaidMod.default;
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: 'strict',
          theme: 'dark',
          flowchart: { useMaxWidth: true },
        });
        const uniqueId = `continuum_mmd_${reactId}_${Date.now()}`;
        const { svg } = await mermaid.render(uniqueId, trimmedCode);
        if (cancelled || !svgHostRef.current) return;
        const attached = attachSanitizedSvg(svgHostRef.current, svg);
        if (!attached) {
          setRenderFailed(true);
          return;
        }
        setRenderedOk(true);
      } catch {
        if (!cancelled) {
          setRenderFailed(true);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [trimmedCode, isSupportedHeader, reactId]);

  return (
    <div className="rounded-xl bg-slate-950 border border-slate-700/80 overflow-hidden my-1.5">
      <div className="flex items-center justify-between px-3 py-1.5 bg-slate-900/90 border-b border-slate-800">
        <span className="text-[10px] font-mono uppercase tracking-wider text-teal-400 flex items-center gap-1.5">
          <GitBranch className="w-3 h-3" />
          Mermaid Architecture Diagram
        </span>
        {renderedOk && (
          <button
            type="button"
            onClick={() => setShowSource((prev) => !prev)}
            className="text-[10px] font-medium px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 inline-flex items-center gap-1"
          >
            {showSource ? <Eye className="w-3 h-3" /> : <Code2 className="w-3 h-3" />}
            {showSource ? 'View Diagram' : 'View Source'}
          </button>
        )}
      </div>

      {/* Host rendered SVG safely whenever Mermaid succeeds */}
      <div
        ref={svgHostRef}
        data-testid="mermaid-diagram-svg"
        className={`p-3 overflow-x-auto ${renderedOk && !showSource ? 'block' : 'hidden'}`}
      />

      {/* Fallback readable source when rendering fails, isn't supported, or user toggles source */}
      {(showSource || renderFailed || !renderedOk) && (
        <pre className="p-3 overflow-x-auto text-[11px] leading-relaxed font-mono text-slate-200">
          <code>{trimmedCode}</code>
        </pre>
      )}
    </div>
  );
};
