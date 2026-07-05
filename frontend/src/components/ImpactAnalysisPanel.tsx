import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { impactService } from '../services/endpoints';
import {
  CheckCircle2, FileCode, AlertTriangle, ChevronDown, ChevronUp,
  GitBranch, Globe, Loader2
} from 'lucide-react';

interface ImpactAnalysisPanelProps {
  repoId: string;
  filePath: string | null;
  compact?: boolean;
}

export default function ImpactAnalysisPanel({ repoId, filePath, compact = false }: ImpactAnalysisPanelProps) {
  const [showAllDependents, setShowAllDependents] = useState(false);

  const { data: impact, isLoading, error } = useQuery({
    queryKey: ['fileImpact', repoId, filePath],
    queryFn: () => impactService.get(repoId, filePath!),
    enabled: !!repoId && !!filePath,
  });

  if (!filePath) {
    return (
      <div className={`flex flex-col items-center justify-center text-center ${compact ? 'py-8' : 'py-16'}`}>
        <FileCode size={28} className="text-zinc-600 mb-3" />
        <h3 className="text-sm font-bold text-zinc-400">Select a file</h3>
        <p className="text-xs text-zinc-500 mt-1 max-w-xs">
          Choose a file to see which capabilities and modules depend on it.
        </p>
      </div>
    );
  }

  if (isLoading) {
    return (
      <div className={`flex flex-col items-center justify-center gap-3 ${compact ? 'py-8' : 'py-16'}`}>
        <Loader2 size={24} className="text-violet-400 animate-spin" />
        <span className="text-xs text-zinc-500 font-semibold">Analyzing impact...</span>
      </div>
    );
  }

  if (error || !impact) {
    return (
      <div className={`text-center ${compact ? 'py-6' : 'py-12'}`}>
        <AlertTriangle size={24} className="text-amber-400 mx-auto mb-2" />
        <p className="text-xs text-zinc-500">Could not analyze impact for this file.</p>
      </div>
    );
  }

  const visibleDependents = showAllDependents
    ? impact.dependent_files
    : impact.dependent_files.slice(0, 10);
  const remaining = impact.dependent_files.length - 10;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div>
        <div className="flex items-center gap-2 mb-1">
          <FileCode size={16} className="text-violet-400 shrink-0" />
          <span className="text-sm font-bold text-zinc-100 truncate">{impact.file_name}</span>
        </div>
        <p className="text-[10px] text-zinc-500 font-mono truncate" title={impact.file_path}>
          {impact.file_path}
        </p>
      </div>

      {/* Capabilities */}
      <div className="glass-card border border-zinc-850 rounded-xl p-4 bg-zinc-900/20">
        <h4 className="text-xs font-bold text-zinc-300 uppercase tracking-wide mb-3">
          This file affects:
        </h4>
        {impact.capabilities.length === 0 ? (
          <p className="text-xs text-zinc-500">No specific capabilities detected in this file.</p>
        ) : (
          <ul className="space-y-2">
            {impact.capabilities.map((cap) => (
              <li key={cap.id} className="flex items-start gap-2.5">
                <CheckCircle2 size={14} className="text-emerald-400 shrink-0 mt-0.5" />
                <div>
                  <span className="text-xs font-semibold text-zinc-200">{cap.label}</span>
                  <p className="text-[10px] text-zinc-500 mt-0.5">{cap.evidence}</p>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Dependent files count */}
      <div className="flex items-center gap-3 p-4 rounded-xl border border-cyan-500/20 bg-cyan-500/5">
        <GitBranch size={18} className="text-cyan-400 shrink-0" />
        <div>
          <div className="text-lg font-bold text-zinc-100">
            {impact.transitive_dependent_count} dependent file{impact.transitive_dependent_count !== 1 ? 's' : ''}
          </div>
          <p className="text-[10px] text-zinc-500">
            {impact.dependent_file_count} direct import{impact.dependent_file_count !== 1 ? 's' : ''}
          </p>
        </div>
      </div>

      {/* Routes */}
      {impact.routes.length > 0 && (
        <div>
          <h4 className="text-[10px] font-bold text-zinc-500 uppercase tracking-wide mb-2 flex items-center gap-1.5">
            <Globe size={12} /> API Routes
          </h4>
          <div className="flex flex-wrap gap-2">
            {impact.routes.map((route, idx) => (
              <span
                key={idx}
                className="text-[10px] font-mono px-2 py-1 rounded-md bg-zinc-800 border border-zinc-700 text-zinc-300"
              >
                <span className="text-violet-400 font-bold">{route.method}</span>{' '}
                {route.path}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Dependent files list */}
      {impact.dependent_files.length > 0 && (
        <div>
          <h4 className="text-[10px] font-bold text-zinc-500 uppercase tracking-wide mb-2">
            Files that depend on this module
          </h4>
          <div className="border border-zinc-800 rounded-lg bg-zinc-950/60 max-h-48 overflow-y-auto">
            {visibleDependents.map((file, idx) => (
              <div
                key={idx}
                className="text-[10px] font-mono text-zinc-400 px-3 py-1.5 border-b border-zinc-800/60 last:border-0 truncate"
                title={file}
              >
                {file}
              </div>
            ))}
          </div>
          {remaining > 0 && (
            <button
              onClick={() => setShowAllDependents(!showAllDependents)}
              className="mt-2 text-[10px] text-violet-400 hover:text-violet-300 font-semibold flex items-center gap-1"
            >
              {showAllDependents ? (
                <><ChevronUp size={12} /> Show fewer</>
              ) : (
                <><ChevronDown size={12} /> and {remaining} more</>
              )}
            </button>
          )}
        </div>
      )}

      {/* Summary */}
      <p className="text-[10px] text-zinc-600 italic border-t border-zinc-800/60 pt-3">
        {impact.downstream_summary}
      </p>
    </div>
  );
}
