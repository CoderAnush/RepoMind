import mermaid from 'mermaid';

const GRAPH_HEADER = /^\s*graph\s+(TD|TB|BT|RL|LR)\s*$/i;
const API_ENDPOINT_NODE = /^\s+\w+\[".+(GET|POST|PUT|DELETE|PATCH).+"\]\s*$/;
const HTTP_METHODS = ['GET', 'POST', 'PUT', 'DELETE', 'PATCH'] as const;

function inferMethod(label: string): string {
  const upper = label.toUpperCase();
  return HTTP_METHODS.find((m) => upper.includes(m)) ?? 'GET';
}

/** Repair duplicate graph headers and broken API map subgraph edges before render. */
export function sanitizeMermaidCode(code: string, diagramType?: string): string {
  const lines = code.split('\n');
  const deduped: string[] = [];
  let seenGraph = false;

  for (const line of lines) {
    if (GRAPH_HEADER.test(line.trim())) {
      if (seenGraph) continue;
      seenGraph = true;
    }
    deduped.push(line);
  }

  let text = deduped.join('\n').trim();
  if (diagramType !== 'API_MAP' || !text.includes('APIEndpoints -->')) {
    return text;
  }

  const endpointNodes: Array<{ id: string; label: string }> = [];
  for (const line of deduped) {
    const match = line.match(/^\s+(\w+)\["([^"]+)"\]\s*$/);
    if (match && API_ENDPOINT_NODE.test(line)) {
      endpointNodes.push({ id: match[1], label: match[2] });
    }
  }
  if (endpointNodes.length === 0) return text;

  const rebuilt = ['graph TD', '    Client(["API Client"])'];
  for (const node of endpointNodes.slice(0, 30)) {
    const method = inferMethod(node.label);
    rebuilt.push(`    ${node.id}["${node.label.replace(/"/g, "'")}"]`);
    rebuilt.push(`    Client -->|${method}| ${node.id}`);
  }
  return rebuilt.join('\n');
}

export function initMermaid() {
  mermaid.initialize({
    startOnLoad: false,
    theme: 'dark',
    securityLevel: 'loose',
    fontFamily: 'Inter, system-ui, sans-serif',
    flowchart: {
      nodeSpacing: 72,
      rankSpacing: 80,
      curve: 'basis',
      padding: 20,
      htmlLabels: true,
    },
    themeVariables: {
      primaryColor: '#3f3f46',
      primaryTextColor: '#e4e4e7',
      primaryBorderColor: '#8B5CF6',
      lineColor: '#71717a',
      secondaryColor: '#27272a',
      tertiaryColor: '#18181b',
      clusterBkg: '#18181b',
      clusterBorder: '#52525b',
      titleColor: '#e4e4e7',
      edgeLabelBackground: '#18181b',
      fontSize: '16px',
    },
  });
}
