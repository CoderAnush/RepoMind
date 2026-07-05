import { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { diagramService } from '../../services/endpoints';
import { apiClient } from '../../services/api';
import { initMermaid, sanitizeMermaidCode } from '../../lib/mermaidConfig';
import type { DiagramType } from '../../types';
import mermaid from 'mermaid';
import {
  Network, ZoomIn, ZoomOut, Maximize2, Minimize2,
  Download, RefreshCw, Sparkles, AlertTriangle
} from 'lucide-react';

initMermaid();

export default function RepoDiagramsPage() {
  const { id } = useParams<{ id: string }>();
  const [activeTab, setActiveTab] = useState<DiagramType>('ARCHITECTURE');
  const [scale, setScale] = useState(1.35);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [svgHtml, setSvgHtml] = useState<string>('');
  const [renderError, setRenderError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<'svg' | 'png' | null>(null);
  const canvasRef = useRef<HTMLDivElement>(null);
  const panStart = useRef({ x: 0, y: 0, panX: 0, panY: 0 });

  const { data: diagrams = [], isLoading, error } = useQuery({
    queryKey: ['diagrams', id],
    queryFn: () => diagramService.list(id!),
    enabled: !!id,
  });

  const activeDiagram = useMemo(() => {
    return diagrams.find(d => d.diagram_type === activeTab) || null;
  }, [diagrams, activeTab]);

  const fitToView = useCallback(() => {
    const wrapper = canvasRef.current;
    if (!wrapper) return;
    const svg = wrapper.querySelector('svg');
    const container = wrapper.parentElement;
    if (!svg || !container) return;

    const bbox = svg.getBBox();
    if (bbox.width === 0 || bbox.height === 0) return;

    const padding = 32;
    const cw = Math.max(container.clientWidth - padding, 320);
    const ch = Math.max(container.clientHeight - padding, 280);
    const fillRatio = 0.92;
    const fitScale = Math.min(cw / bbox.width, ch / bbox.height) * fillRatio;

    // Large diagrams: fit to viewport but stay readable (min 0.85)
    // Small diagrams: scale up to fill the canvas (max 2.25)
    const nextScale =
      fitScale < 1
        ? Math.max(0.85, fitScale)
        : Math.min(fitScale, 2.25);

    setScale(nextScale);
    setPan({ x: 0, y: 0 });
  }, []);

  useEffect(() => {
    setRenderError(null);
    setSvgHtml('');

    if (!activeDiagram?.code) return;

    const renderId = `mermaid-canvas-${activeDiagram.id}`;

    const runRenderer = async () => {
      const mermaidCode = sanitizeMermaidCode(activeDiagram.code, activeDiagram.diagram_type);
      try {
        const { svg } = await mermaid.render(renderId, mermaidCode);
        setSvgHtml(svg);
      } catch (err: unknown) {
        console.error('Mermaid render error:', err);
        const detail = err instanceof Error ? err.message : 'Unknown render error';
        setRenderError(`Diagram could not be rendered. ${detail}`);
        const badgeElem = document.getElementById(renderId);
        if (badgeElem) badgeElem.remove();
      }
    };

    runRenderer();
  }, [activeDiagram]);

  useEffect(() => {
    if (svgHtml) {
      requestAnimationFrame(() => fitToView());
    }
  }, [svgHtml, activeTab, fitToView]);

  const handleZoomIn = () => setScale(s => Math.min(s + 0.2, 4));
  const handleZoomOut = () => setScale(s => Math.max(s - 0.2, 0.5));
  const handleResetZoom = () => fitToView();

  const handleExport = async (format: 'svg' | 'png') => {
    if (!activeDiagram || !id) return;
    setExporting(format);
    try {
      const { data } = await apiClient.get(
        `/repositories/${id}/diagrams/${activeDiagram.id}/${format}`,
        { responseType: 'blob' }
      );
      const url = URL.createObjectURL(data);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${activeDiagram.diagram_type.toLowerCase()}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Export failed:', err);
    } finally {
      setExporting(null);
    }
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    setIsPanning(true);
    panStart.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y };
    (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!isPanning) return;
    setPan({
      x: panStart.current.panX + (e.clientX - panStart.current.x),
      y: panStart.current.panY + (e.clientY - panStart.current.y),
    });
  };

  const onPointerUp = () => setIsPanning(false);

  const tabs: { type: DiagramType; label: string }[] = [
    { type: 'ARCHITECTURE', label: 'Architecture' },
    { type: 'COMPONENT', label: 'Components' },
    { type: 'DEPENDENCY', label: 'Dependencies' },
    { type: 'CLASS', label: 'Classes' },
    { type: 'SEQUENCE', label: 'Sequence' },
    { type: 'DATA_MODEL', label: 'Data Model' },
    { type: 'DEPLOYMENT', label: 'Deployment' },
    { type: 'API_MAP', label: 'API Map' },
  ];

  const canvasContent = (
    <>
      {renderError ? (
        <div className="text-center max-w-sm">
          <AlertTriangle size={24} className="text-amber-400 mx-auto mb-2" />
          <h4 className="text-xs font-bold text-zinc-200">Renderer Warning</h4>
          <p className="text-[10px] text-zinc-500 mt-1">{renderError}</p>
        </div>
      ) : svgHtml ? (
        <div
          ref={canvasRef}
          className={`mermaid-wrapper flex items-center justify-center select-none ${isPanning ? 'cursor-grabbing' : 'cursor-grab'}`}
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${scale})`,
            transformOrigin: 'center center',
            transition: isPanning ? 'none' : 'transform 0.15s ease-out',
          }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={onPointerUp}
          dangerouslySetInnerHTML={{ __html: svgHtml }}
        />
      ) : (
        <div className="flex flex-col items-center gap-2">
          <RefreshCw size={20} className="text-violet-400 animate-spin" />
          <span className="text-[10px] text-zinc-500 font-semibold uppercase tracking-wider">Parsing Mermaid syntax...</span>
        </div>
      )}
    </>
  );

  if (isLoading) {
    return (
      <div className="flex-1 bg-zinc-950 flex flex-col p-6 md:p-8 space-y-6">
        <div className="skeleton h-12 w-full" />
        <div className="skeleton h-8 w-1/3" />
        <div className="skeleton h-96 w-full flex-1" />
      </div>
    );
  }

  if (error || diagrams.length === 0) {
    return (
      <div className="flex-1 bg-zinc-950 flex items-center justify-center p-6 text-center">
        <div className="max-w-md glass-card p-8 border-zinc-850 bg-zinc-900/10">
          <AlertTriangle size={32} className="text-zinc-500 mx-auto mb-3" />
          <h2 className="text-base font-bold text-zinc-200">No Diagrams Generated</h2>
          <p className="text-xs text-zinc-500 mt-2">
            No diagrams could be constructed for this workspace. Wait for analysis pipelines to compile.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-zinc-950 p-6 md:p-8 space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-zinc-800/60 pb-5">
        <div>
          <h1 className="text-xl font-bold text-zinc-100 flex items-center gap-2">
            <Network size={18} className="text-violet-400" />
            Diagram Viewer
          </h1>
          <p className="text-xs text-zinc-500 mt-0.5">Explore architecture, components, dependencies, classes, sequences, data models, deployment, and API maps.</p>
        </div>

        {activeDiagram && (
          <div className="flex items-center gap-2">
            <button onClick={handleZoomIn} className="p-2 rounded bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition-colors" title="Zoom In">
              <ZoomIn size={14} />
            </button>
            <button onClick={handleZoomOut} className="p-2 rounded bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition-colors" title="Zoom Out">
              <ZoomOut size={14} />
            </button>
            <button onClick={handleResetZoom} className="px-2.5 py-2 rounded bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-[10px] text-zinc-400 hover:text-zinc-200 font-bold transition-colors">
              Fit
            </button>
            <button onClick={() => setIsFullscreen(!isFullscreen)} className="p-2 rounded bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition-colors" title="Fullscreen">
              <Maximize2 size={14} />
            </button>
            <button
              onClick={() => handleExport('svg')}
              disabled={exporting !== null}
              className="btn-secondary py-2 px-3 text-xs flex items-center gap-1 bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-300 font-semibold disabled:opacity-50"
            >
              <Download size={12} /> {exporting === 'svg' ? '...' : 'SVG'}
            </button>
            <button
              onClick={() => handleExport('png')}
              disabled={exporting !== null}
              className="btn-secondary py-2 px-3 text-xs flex items-center gap-1 bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-300 font-semibold disabled:opacity-50"
            >
              <Download size={12} /> {exporting === 'png' ? '...' : 'PNG'}
            </button>
          </div>
        )}
      </div>

      <div className="flex flex-wrap border-b border-zinc-800/60 pb-px gap-x-1">
        {tabs.map((tab) => (
          <button
            key={tab.type}
            onClick={() => {
              setActiveTab(tab.type);
              setPan({ x: 0, y: 0 });
            }}
            className={activeTab === tab.type ? 'tab-item-active text-xs font-semibold' : 'tab-item-inactive text-xs font-semibold'}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 glass-card border border-zinc-850 rounded-xl relative overflow-hidden bg-zinc-950/40 flex items-center justify-center p-4 min-h-[420px] md:min-h-[520px]">
        <div className="absolute inset-0 bg-grid-pattern opacity-[0.1] pointer-events-none" />
        {canvasContent}
      </div>

      {isFullscreen && activeDiagram && (
        <div className="fixed inset-0 z-50 bg-zinc-950/95 flex flex-col p-6">
          <div className="flex items-center justify-between border-b border-zinc-800/80 pb-4 mb-4">
            <div className="flex items-center gap-2">
              <Sparkles size={16} className="text-violet-400" />
              <span className="text-sm font-bold text-zinc-200">{activeDiagram.diagram_type} Diagram</span>
            </div>
            <div className="flex items-center gap-2">
              <button onClick={handleZoomIn} className="p-2 rounded bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-400">
                <ZoomIn size={14} />
              </button>
              <button onClick={handleZoomOut} className="p-2 rounded bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-400">
                <ZoomOut size={14} />
              </button>
              <button onClick={handleResetZoom} className="px-2.5 py-2 rounded bg-zinc-900 border border-zinc-850 text-[10px] text-zinc-400 font-bold">
                Fit
              </button>
              <button onClick={() => setIsFullscreen(false)} className="btn-secondary py-2 px-3 text-xs flex items-center gap-1">
                <Minimize2 size={12} /> Close Fullscreen
              </button>
            </div>
          </div>
          <div className="flex-1 flex items-center justify-center overflow-auto p-12">
            {canvasContent}
          </div>
        </div>
      )}
    </div>
  );
}
