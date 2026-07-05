import { useState, useMemo, useEffect } from 'react';
import { useParams, useSearchParams, useOutletContext } from 'react-router-dom';
import type { Repository } from '../../types';
import ImpactAnalysisPanel from '../../components/ImpactAnalysisPanel';
import { Search, Zap, FileCode } from 'lucide-react';

interface OutletContext {
  repo: Repository;
  refetch: () => void;
}

export default function RepoImpactPage() {
  const { id } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { repo } = useOutletContext<OutletContext>();
  const [searchTerm, setSearchTerm] = useState('');
  const [selectedFile, setSelectedFile] = useState<string | null>(searchParams.get('file'));

  const fileList = repo.metadata_info?.file_list ?? [];

  useEffect(() => {
    const param = searchParams.get('file');
    if (param) setSelectedFile(param);
  }, [searchParams]);

  const filteredFiles = useMemo(() => {
    if (!searchTerm) return fileList;
    const q = searchTerm.toLowerCase();
    return fileList.filter(f => f.toLowerCase().includes(q));
  }, [fileList, searchTerm]);

  const handleSelectFile = (file: string) => {
    setSelectedFile(file);
    setSearchParams({ file });
  };

  return (
    <div className="flex-1 flex overflow-hidden bg-zinc-950">
      {/* File picker sidebar */}
      <aside className="w-72 border-r border-zinc-800/60 flex flex-col bg-zinc-900/10 shrink-0">
        <div className="p-4 border-b border-zinc-800/60">
          <h2 className="text-sm font-bold text-zinc-200 flex items-center gap-2 mb-3">
            <Zap size={16} className="text-violet-400" />
            Impact Analysis
          </h2>
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              placeholder="Search files..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full bg-zinc-950 border border-zinc-800/80 rounded-lg pl-8 pr-3 py-1.5 text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-violet-500/60"
            />
          </div>
        </div>

        <nav className="p-2 space-y-0.5 overflow-y-auto flex-1">
          {filteredFiles.length === 0 ? (
            <p className="text-[10px] text-zinc-600 text-center py-6">No files match your search.</p>
          ) : (
            filteredFiles.map((file) => {
              const isSelected = selectedFile === file;
              return (
                <button
                  key={file}
                  onClick={() => handleSelectFile(file)}
                  className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-left text-[10px] font-mono transition-all ${
                    isSelected
                      ? 'bg-violet-500/10 text-violet-400 border border-violet-500/20'
                      : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800/40'
                  }`}
                >
                  <FileCode size={12} className={isSelected ? 'text-violet-400' : 'text-zinc-600'} />
                  <span className="truncate">{file}</span>
                </button>
              );
            })
          )}
        </nav>
      </aside>

      {/* Impact panel */}
      <div className="flex-1 overflow-y-auto p-6 md:p-8">
        <ImpactAnalysisPanel repoId={id!} filePath={selectedFile} />
      </div>
    </div>
  );
}
