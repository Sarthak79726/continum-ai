import React from 'react';
import { MermaidDiagram } from './MermaidDiagram';

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

const SAFE_URL_RE = /^(?:https?:\/\/|\/|#)/i;

function isSafeHref(url: string): boolean {
  const trimmed = (url || '').trim();
  return SAFE_URL_RE.test(trimmed);
}

/**
 * Unescapes common Markdown backslash escapes (`\*`, `\_`, `` \` ``, `\#`) for readable prose.
 */
function unescapeMarkdownText(text: string): string {
  return text.replace(/\\([\\`*_{}[\]()#+\-.!])/g, '$1');
}

/**
 * Parses inline Markdown spans (code, links, bold, italic) safely into React nodes
 * without any HTML injection (`dangerouslySetInnerHTML` is never used).
 */
export function renderInlineMarkdown(rawText: string, keyPrefix = 'in'): React.ReactNode[] {
  // Normalize malformed leftover unmatched `**` markers cleanly without disturbing single `*` math expressions
  let text = rawText || '';
  const doubleStarMatches = text.match(/\*\*/g);
  if (doubleStarMatches && doubleStarMatches.length % 2 === 1) {
    const lastIdx = text.lastIndexOf('**');
    if (lastIdx !== -1) {
      text = text.slice(0, lastIdx) + text.slice(lastIdx + 2);
    }
  }

  const nodes: React.ReactNode[] = [];
  let i = 0;
  let segIdx = 0;
  let plainBuf = '';

  const flushPlain = () => {
    if (plainBuf) {
      nodes.push(
        <React.Fragment key={`${keyPrefix}-t-${segIdx++}`}>
          {unescapeMarkdownText(plainBuf)}
        </React.Fragment>
      );
      plainBuf = '';
    }
  };

  while (i < text.length) {
    // Escaped character
    if (text[i] === '\\' && i + 1 < text.length) {
      plainBuf += text[i + 1];
      i += 2;
      continue;
    }

    // Inline code: `code`
    if (text[i] === '`') {
      const closeIdx = text.indexOf('`', i + 1);
      if (closeIdx !== -1 && closeIdx > i + 1) {
        flushPlain();
        const codeText = text.slice(i + 1, closeIdx);
        nodes.push(
          <code
            key={`${keyPrefix}-c-${segIdx++}`}
            className="px-1.5 py-0.5 mx-0.5 rounded bg-slate-900/90 text-teal-200 border border-slate-700/80 font-mono text-[11px] break-all"
          >
            {codeText}
          </code>
        );
        i = closeIdx + 1;
        continue;
      }
      // Skip orphan unmatched backtick rather than rendering broken literal syntax
      i += 1;
      continue;
    }

    // Markdown link: [label](url)
    if (text[i] === '[') {
      const midIdx = text.indexOf('](', i + 1);
      if (midIdx !== -1) {
        const endParen = text.indexOf(')', midIdx + 2);
        if (endParen !== -1 && !text.slice(i + 1, midIdx).includes('\n')) {
          const label = text.slice(i + 1, midIdx);
          const href = text.slice(midIdx + 2, endParen).trim();
          flushPlain();
          if (isSafeHref(href)) {
            const isExternal = /^https?:\/\//i.test(href);
            nodes.push(
              <a
                key={`${keyPrefix}-a-${segIdx++}`}
                href={href}
                target={isExternal ? '_blank' : undefined}
                rel={isExternal ? 'noopener noreferrer' : undefined}
                className="text-teal-300 hover:text-teal-200 underline underline-offset-2 break-all"
              >
                {renderInlineMarkdown(label, `${keyPrefix}-la-${segIdx}`)}
              </a>
            );
          } else {
            nodes.push(
              <React.Fragment key={`${keyPrefix}-lt-${segIdx++}`}>
                {renderInlineMarkdown(label, `${keyPrefix}-lt-${segIdx}`)}
              </React.Fragment>
            );
          }
          i = endParen + 1;
          continue;
        }
      }
    }

    // Bold: **text** or __text__
    if ((text[i] === '*' && text[i + 1] === '*') || (text[i] === '_' && text[i + 1] === '_')) {
      const marker = text.slice(i, i + 2);
      const closeIdx = text.indexOf(marker, i + 2);
      if (closeIdx !== -1 && closeIdx > i + 2) {
        flushPlain();
        const inner = text.slice(i + 2, closeIdx);
        nodes.push(
          <strong key={`${keyPrefix}-b-${segIdx++}`} className="font-semibold text-white">
            {renderInlineMarkdown(inner, `${keyPrefix}-bi-${segIdx}`)}
          </strong>
        );
        i = closeIdx + 2;
        continue;
      }
      // Orphan ** fallback: skip marker cleanly
      i += 2;
      continue;
    }

    // Italic: *text* (require non-space immediately after opening '*' and before closing '*')
    if (text[i] === '*' && i + 1 < text.length && text[i + 1] !== ' ' && text[i + 1] !== '*') {
      const closeIdx = text.indexOf('*', i + 1);
      if (closeIdx !== -1 && closeIdx > i + 1 && text[closeIdx - 1] !== ' ') {
        flushPlain();
        const inner = text.slice(i + 1, closeIdx);
        nodes.push(
          <em key={`${keyPrefix}-em-${segIdx++}`} className="italic text-slate-100">
            {renderInlineMarkdown(inner, `${keyPrefix}-emi-${segIdx}`)}
          </em>
        );
        i = closeIdx + 1;
        continue;
      }
    }

    plainBuf += text[i];
    i += 1;
  }

  flushPlain();
  return nodes;
}

interface ListItemNode {
  text: string;
  children: string[];
}

function isTableRow(line: string): boolean {
  const t = line.trim();
  return t.startsWith('|') && t.endsWith('|') && t.length >= 3;
}

function isTableSeparator(line: string): boolean {
  const t = line.trim();
  if (!t.startsWith('|')) return false;
  const cells = t.slice(1, -1).split('|').map((c) => c.trim());
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseTableCells(line: string): string[] {
  const t = line.trim();
  const stripped = t.startsWith('|') ? t.slice(1) : t;
  const trimmedEnd = stripped.endsWith('|') ? stripped.slice(0, -1) : stripped;
  return trimmedEnd.split('|').map((c) => c.trim());
}

/**
 * Pure-React Markdown renderer built for Continuum AI responses.
 * Renders headings, bold/italic, inline code, fenced code blocks, ordered/unordered lists,
 * blockquotes, horizontal rules, tables, and safe links without raw HTML injection.
 */
export const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({ content, className = '' }) => {
  const normalized = (content || '').replace(/\r\n/g, '\n').trim();
  if (!normalized) return null;

  const lines = normalized.split('\n');
  const blocks: React.ReactNode[] = [];
  let idx = 0;
  let blockKey = 0;

  while (idx < lines.length) {
    const line = lines[idx];
    const trimmed = line.trim();

    if (!trimmed) {
      idx += 1;
      continue;
    }

    // Fenced code block ```lang ... ```
    const fenceMatch = trimmed.match(/^```([a-zA-Z0-9_+-]*)/);
    if (fenceMatch) {
      const lang = fenceMatch[1] || '';
      const codeLines: string[] = [];
      idx += 1;
      while (idx < lines.length && !lines[idx].trim().startsWith('```')) {
        codeLines.push(lines[idx]);
        idx += 1;
      }
      if (idx < lines.length && lines[idx].trim().startsWith('```')) {
        idx += 1;
      }
      if (lang.toLowerCase() === 'mermaid') {
        blocks.push(<MermaidDiagram key={`blk-${blockKey++}`} code={codeLines.join('\n')} />);
        continue;
      }
      blocks.push(
        <div
          key={`blk-${blockKey++}`}
          className="rounded-xl bg-slate-950 border border-slate-700/80 overflow-hidden my-1"
        >
          {lang && (
            <div className="px-3 py-1 bg-slate-900/90 border-b border-slate-800 text-[10px] font-mono uppercase tracking-wider text-slate-400">
              {lang}
            </div>
          )}
          <pre className="p-3 overflow-x-auto text-[11px] leading-relaxed font-mono text-slate-200">
            <code>{codeLines.join('\n')}</code>
          </pre>
        </div>
      );
      continue;
    }

    // Horizontal rule
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`blk-${blockKey++}`} className="border-slate-700/70 my-2" />);
      idx += 1;
      continue;
    }

    // Markdown heading: # to ####
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const headingText = headingMatch[2].replace(/\s+#+$/, '').trim();
      const headingClasses =
        level === 1
          ? 'text-sm font-bold text-white pt-1.5 first:pt-0'
          : level === 2
          ? 'text-[13px] font-bold text-teal-300 pt-1.5 first:pt-0'
          : 'text-xs font-bold uppercase tracking-wider text-teal-400 pt-1.5 first:pt-0';
      blocks.push(
        <h4 key={`blk-${blockKey++}`} className={headingClasses}>
          {renderInlineMarkdown(headingText, `hd-${blockKey}`)}
        </h4>
      );
      idx += 1;
      continue;
    }

    // Markdown table
    if (idx + 1 < lines.length && isTableRow(line) && isTableSeparator(lines[idx + 1])) {
      const headers = parseTableCells(line);
      idx += 2;
      const rows: string[][] = [];
      while (idx < lines.length && isTableRow(lines[idx])) {
        rows.push(parseTableCells(lines[idx]));
        idx += 1;
      }
      blocks.push(
        <div key={`blk-${blockKey++}`} className="overflow-x-auto rounded-xl border border-slate-700/80 my-1">
          <table className="min-w-full text-left text-xs border-collapse">
            <thead className="bg-slate-900/90 text-teal-300">
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi} className="px-3 py-2 font-semibold border-b border-slate-700/80">
                    {renderInlineMarkdown(h, `th-${blockKey}-${hi}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-950/40">
              {rows.map((row, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => (
                    <td key={ci} className="px-3 py-2 text-slate-200 align-top">
                      {renderInlineMarkdown(row[ci] || '', `td-${blockKey}-${ri}-${ci}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote: > ...
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (idx < lines.length && lines[idx].trim().startsWith('>')) {
        quoteLines.push(lines[idx].trim().replace(/^>\s?/, ''));
        idx += 1;
      }
      blocks.push(
        <blockquote
          key={`blk-${blockKey++}`}
          className="pl-3 border-l-2 border-teal-500/60 text-slate-300 italic space-y-1 my-1"
        >
          {quoteLines.map((ql, qi) => (
            <p key={qi}>{renderInlineMarkdown(ql, `bq-${blockKey}-${qi}`)}</p>
          ))}
        </blockquote>
      );
      continue;
    }

    // Ordered list: 1. item
    const olFirst = line.match(/^\s*(\d+)[.)]\s+(.+)$/);
    if (olFirst) {
      const startNum = parseInt(olFirst[1], 10) || 1;
      const items: ListItemNode[] = [];
      while (idx < lines.length) {
        const curr = lines[idx];
        const m = curr.match(/^\s*\d+[.)]\s+(.+)$/);
        if (m) {
          items.push({ text: m[1].trim(), children: [] });
          idx += 1;
          continue;
        }
        const sub = curr.match(/^\s{2,}[-*•]\s+(.+)$/);
        if (sub && items.length > 0) {
          items[items.length - 1].children.push(sub[1].trim());
          idx += 1;
          continue;
        }
        break;
      }
      blocks.push(
        <ol
          key={`blk-${blockKey++}`}
          start={startNum}
          className="list-decimal pl-5 space-y-1.5 text-slate-200 marker:text-teal-400 marker:font-semibold"
        >
          {items.map((item, ii) => (
            <li key={ii} className="leading-relaxed">
              <span>{renderInlineMarkdown(item.text, `ol-${blockKey}-${ii}`)}</span>
              {item.children.length > 0 && (
                <ul className="list-disc pl-4 mt-1 space-y-1 text-slate-300">
                  {item.children.map((ch, ci) => (
                    <li key={ci}>{renderInlineMarkdown(ch, `ols-${blockKey}-${ii}-${ci}`)}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      );
      continue;
    }

    // Unordered list: - item / * item / • item
    const ulFirst = line.match(/^\s*[-*•]\s+(.+)$/);
    if (ulFirst) {
      const items: ListItemNode[] = [];
      while (idx < lines.length) {
        const curr = lines[idx];
        const nested = curr.match(/^\s{2,}[-*•]\s+(.+)$/);
        if (nested && items.length > 0) {
          items[items.length - 1].children.push(nested[1].trim());
          idx += 1;
          continue;
        }
        const top = curr.match(/^\s*[-*•]\s+(.+)$/);
        if (top) {
          items.push({ text: top[1].trim(), children: [] });
          idx += 1;
          continue;
        }
        break;
      }
      blocks.push(
        <ul
          key={`blk-${blockKey++}`}
          className="list-disc pl-5 space-y-1.5 text-slate-200 marker:text-teal-400"
        >
          {items.map((item, ii) => (
            <li key={ii} className="leading-relaxed">
              <span>{renderInlineMarkdown(item.text, `ul-${blockKey}-${ii}`)}</span>
              {item.children.length > 0 && (
                <ul className="list-circle pl-4 mt-1 space-y-1 text-slate-300">
                  {item.children.map((ch, ci) => (
                    <li key={ci}>{renderInlineMarkdown(ch, `uls-${blockKey}-${ii}-${ci}`)}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Paragraph (join contiguous plain prose lines cleanly)
    const paraLines: string[] = [];
    while (idx < lines.length) {
      const pLine = lines[idx];
      const pTrim = pLine.trim();
      if (
        !pTrim ||
        /^```/.test(pTrim) ||
        /^(#{1,4})\s+/.test(pTrim) ||
        /^(?:-{3,}|\*{3,}|_{3,})$/.test(pTrim) ||
        pTrim.startsWith('>') ||
        /^\s*\d+[.)]\s+/.test(pLine) ||
        /^\s*[-*•]\s+/.test(pLine) ||
        (idx + 1 < lines.length && isTableRow(pLine) && isTableSeparator(lines[idx + 1]))
      ) {
        break;
      }
      paraLines.push(pTrim);
      idx += 1;
    }
    if (paraLines.length > 0) {
      blocks.push(
        <p key={`blk-${blockKey++}`} className="leading-relaxed text-slate-200">
          {renderInlineMarkdown(paraLines.join(' '), `p-${blockKey}`)}
        </p>
      );
    } else {
      idx += 1;
    }
  }

  return <div className={`space-y-2.5 text-[13px] leading-relaxed break-words min-w-0 ${className}`}>{blocks}</div>;
};
