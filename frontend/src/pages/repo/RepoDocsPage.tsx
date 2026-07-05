import { useState, useMemo, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { docsService } from '../../services/endpoints';
import ReactMarkdown from 'react-markdown';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { tomorrow } from 'react-syntax-highlighter/dist/esm/styles/prism';
import {
  FileText, Search, Copy, Check, Calendar,
  BookOpen, ShieldAlert, Sparkles, AlertCircle
} from 'lucide-react';

const CANONICAL_DOC_ORDER = [
  'README',
  'PROJECT_OVERVIEW',
  'INSTALLATION',
  'USAGE',
  'API_DOCUMENTATION',
  'DEVELOPER_ONBOARDING',
  'API_REFERENCE',
] as const;

const DOC_LABELS: Record<string, string> = {
  README: 'README',
  PROJECT_OVERVIEW: 'Project Overview',
  INSTALLATION: 'Installation Guide',
  USAGE: 'Usage Guide',
  API_DOCUMENTATION: 'API Documentation',
  DEVELOPER_ONBOARDING: 'Developer Onboarding',
  API_REFERENCE: 'API Reference',
};

export default function RepoDocsPage() {
  const { id } = useParams<{ id: string }>();
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [copied, setCopied] = useState(false);

  const { data: docs = [], isLoading, error } = useQuery({
    queryKey: ['docs', id],
    queryFn: () => docsService.list(id!),
    enabled: !!id,
  });

  const docsByType = useMemo(() => {
    const map = new Map<string, typeof docs[0]>();
    docs.forEach(doc => map.set(doc.doc_type, doc));
    return map;
  }, [docs]);

  const sidebarItems = useMemo(() => {
    return CANONICAL_DOC_ORDER.map(docType => ({
      docType,
      label: DOC_LABELS[docType] || docType,
      doc: docsByType.get(docType) ?? null,
    }));
  }, [docsByType]);

  const missingCount = sidebarItems.filter(item => !item.doc).length;

  useEffect(() => {
    if (docs.length > 0 && !selectedDocId) {
      const firstAvailable = sidebarItems.find(item => item.doc);
      if (firstAvailable?.doc) {
        setSelectedDocId(firstAvailable.doc.id);
      }
    }
  }, [docs, selectedDocId, sidebarItems]);

  const activeDoc = useMemo(() => {
    return docs.find(doc => doc.id === selectedDocId) || null;
  }, [docs, selectedDocId]);

  const filteredSidebar = useMemo(() => {
    if (!searchTerm) return sidebarItems;
    const q = searchTerm.toLowerCase();
    return sidebarItems.filter(item =>
      item.label.toLowerCase().includes(q) ||
      (item.doc?.content.toLowerCase().includes(q) ?? false)
    );
  }, [sidebarItems, searchTerm]);

  const handleCopy = async () => {
    if (!activeDoc) return;
    try {
      await navigator.clipboard.writeText(activeDoc.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      console.error('Failed to copy text:', err);
    }
  };

  const renderers = {
    code({ node, inline, className, children, ...props }: any) {
      const match = /language-(\w+)/.exec(className || '');
      return !inline && match ? (
        <div className="relative group my-4">
          <div className="absolute right-3 top-3 opacity-0 group-hover:opacity-100 transition-opacity z-10">
            <button
              onClick={() => navigator.clipboard.writeText(String(children).replace(/\n$/, ''))}
              className="p-1.5 rounded bg-zinc-800 border border-zinc-700 text-zinc-400 hover:text-zinc-200 transition-colors"
              title="Copy snippet"
            >
              <Copy size={11} />
            </button>
          </div>
          <SyntaxHighlighter
            {...props}
            style={tomorrow}
            language={match[1]}
            PreTag="div"
            className="rounded-xl border border-zinc-800/80 !m-0 !bg-zinc-900/60"
          >
            {String(children).replace(/\n$/, '')}
          </SyntaxHighlighter>
        </div>
      ) : (
        <code className={className} {...props}>
          {children}
        </code>
      );
    }
  };

  if (isLoading) {
    return (
      <div className="flex-1 bg-zinc-950 flex p-6 gap-6">
        <div className="w-64 border-r border-zinc-850 pr-6 space-y-4">
          <div className="skeleton h-8 w-full" />
          <div className="skeleton h-12 w-full" />
          <div className="skeleton h-12 w-full" />
          <div className="skeleton h-12 w-full" />
        </div>
        <div className="flex-1 space-y-6">
          <div className="skeleton h-10 w-2/3" />
          <div className="skeleton h-6 w-1/4" />
          <div className="skeleton h-80 w-full" />
        </div>
      </div>
    );
  }

  if (error || docs.length === 0) {
    return (
      <div className="flex-1 bg-zinc-950 flex items-center justify-center p-6 text-center">
        <div className="max-w-md glass-card p-8 border-zinc-850 bg-zinc-900/10">
          <ShieldAlert size={32} className="text-zinc-500 mx-auto mb-3" />
          <h2 className="text-base font-bold text-zinc-200 font-sans">No Documentation Generated</h2>
          <p className="text-xs text-zinc-500 mt-2">
            No documentation has been generated yet for this workspace. Wait for analysis completion or click analyze.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex overflow-hidden bg-zinc-950">
      <aside className="w-64 border-r border-zinc-800/60 flex flex-col bg-zinc-900/10 shrink-0">
        <div className="p-4 border-b border-zinc-800/60 space-y-2">
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500">
              <Search size={14} />
            </span>
            <input
              type="text"
              placeholder="Search documents..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full bg-zinc-950 border border-zinc-800/80 rounded-lg pl-8 pr-3 py-1.5 text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-violet-500/60"
            />
          </div>
          {missingCount > 0 && (
            <div className="flex items-center gap-1.5 text-[10px] text-amber-400/90 bg-amber-500/10 border border-amber-500/20 rounded-lg px-2 py-1.5">
              <AlertCircle size={12} />
              {missingCount} of 7 docs missing
            </div>
          )}
        </div>

        <nav className="p-3 space-y-0.5 overflow-y-auto flex-1">
          {filteredSidebar.map((item) => {
            const isSelected = item.doc?.id === selectedDocId;
            const isMissing = !item.doc;
            return (
              <button
                key={item.docType}
                onClick={() => item.doc && setSelectedDocId(item.doc.id)}
                disabled={isMissing}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left text-xs font-semibold transition-all duration-150 ${
                  isMissing
                    ? 'text-zinc-600 cursor-not-allowed opacity-60'
                    : isSelected
                    ? 'bg-violet-500/10 text-violet-400 border border-violet-500/20'
                    : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800/40'
                }`}
              >
                <FileText size={14} className={isSelected ? 'text-violet-400' : isMissing ? 'text-zinc-700' : 'text-zinc-500'} />
                <span className="truncate flex-1">{item.label}</span>
                {isMissing && (
                  <span className="text-[8px] uppercase font-bold text-amber-500/80 bg-amber-500/10 border border-amber-500/20 px-1 py-0.5 rounded shrink-0">
                    Missing
                  </span>
                )}
              </button>
            );
          })}
          {filteredSidebar.length === 0 && (
            <div className="text-[10px] text-zinc-600 text-center py-6">No matching documents found.</div>
          )}
        </nav>
      </aside>

      <div className="flex-1 overflow-y-auto p-6 md:p-8 space-y-6 relative flex flex-col">
        {activeDoc ? (
          <>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-zinc-800/60 pb-5">
              <div>
                <h1 className="text-xl font-bold text-zinc-100 flex items-center gap-2">
                  <BookOpen size={18} className="text-violet-400" />
                  {activeDoc.title}
                </h1>
                <div className="flex items-center gap-1.5 mt-1">
                  <Calendar size={12} className="text-zinc-500" />
                  <span className="text-[10px] text-zinc-500">
                    Updated {new Date(activeDoc.updated_at || Date.now()).toLocaleDateString(undefined, {
                      month: 'short',
                      day: 'numeric',
                      year: 'numeric'
                    })}
                  </span>
                  <span className="text-[10px] bg-zinc-800 text-zinc-400 border border-zinc-700 px-1.5 py-0.5 rounded font-mono uppercase ml-2">
                    {activeDoc.doc_type}
                  </span>
                </div>
              </div>

              <button
                onClick={handleCopy}
                className="btn-secondary py-2 px-3 text-xs flex items-center gap-1.5 bg-zinc-900 border border-zinc-850 hover:bg-zinc-800 text-zinc-300 font-semibold"
              >
                {copied ? (
                  <>
                    <Check size={13} className="text-emerald-400" /> Copied!
                  </>
                ) : (
                  <>
                    <Copy size={13} /> Copy Markdown
                  </>
                )}
              </button>
            </div>

            <div className="markdown-body flex-1 max-w-4xl">
              <ReactMarkdown components={renderers}>
                {activeDoc.content}
              </ReactMarkdown>
            </div>
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center">
            <Sparkles size={28} className="text-zinc-600 animate-pulse mb-3" />
            <h3 className="text-sm font-bold text-zinc-400">Select a document</h3>
            <p className="text-xs text-zinc-500 mt-1">Choose a markdown guide from the list on the left to read.</p>
          </div>
        )}
      </div>
    </div>
  );
}
