import React from 'react';

interface MarkdownRendererProps {
    content: string;
    compact?: boolean;
}

const nextNonEmptyLine = (lines: string[], startIndex: number): string | undefined => {
    for (let j = startIndex; j < lines.length; j++) {
        const trimmed = lines[j].trim();
        if (trimmed !== '') return trimmed;
    }
    return undefined;
};

const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({ content, compact = false }) => {
    const lines = content.split('\n');

    const renderedLines: React.ReactNode[] = [];
    let lastNonEmptyTrimmed = '';
    let i = 0;
    while (i < lines.length) {
        const line = lines[i];
        const trimmedLine = line.trim();

        // Fenced code blocks
        if (trimmedLine.startsWith('```')) {
            const blockLines: string[] = [];
            i++;
            while (i < lines.length && !lines[i].trim().startsWith('```')) {
                blockLines.push(lines[i]);
                i++;
            }
            renderedLines.push(
                <pre key={`code-block-${i}`} className="bg-zinc-900 border border-zinc-700 rounded-lg p-4 my-3 overflow-x-auto">
                    <code className="text-zinc-300 text-sm font-mono whitespace-pre">{blockLines.join('\n')}</code>
                </pre>
            );
            lastNonEmptyTrimmed = '```';
            i++; // skip closing ```
            continue;
        }

        renderedLines.push(renderLine(line, trimmedLine, i, lines, lastNonEmptyTrimmed, compact));
        if (trimmedLine !== '') {
            lastNonEmptyTrimmed = trimmedLine;
        }
        i++;
    }

    return <div className="font-sans w-full">{renderedLines}</div>;
};

const renderLine = (
    line: string,
    trimmedLine: string,
    index: number,
    lines: string[],
    prevNonEmptyTrimmed: string,
    compact: boolean
): React.ReactNode => {

        // Headers
        if (line.startsWith('#### ') || line.startsWith('### ')) {
            const cls = compact
                ? "text-sm font-bold text-cp-yellow mt-3 mb-1"
                : "text-xl font-bold text-yellow-400 mt-5 mb-1";
            return <h3 key={index} className={cls}>{processInline(line.replace(/^#{3,4} /, ''))}</h3>;
        }
        if (line.startsWith('## ')) {
            const cls = compact
                ? "text-base font-bold text-white mt-4 mb-2 border-b border-zinc-700 pb-1"
                : "text-2xl font-extrabold text-white mt-8 mb-4 border-b border-zinc-800 pb-2";
            const hrCls = compact ? "border-zinc-800 my-2" : "border-zinc-800 my-6";
            const alreadyHasSeparator = prevNonEmptyTrimmed === '---' || prevNonEmptyTrimmed === '***';
            const needsSeparator = index > 0 && !alreadyHasSeparator;
            return (
                <React.Fragment key={index}>
                    {needsSeparator && <hr className={hrCls} />}
                    <h2 className={cls}>{processInline(line.replace('## ', ''))}</h2>
                </React.Fragment>
            );
        }
        if (line.startsWith('# ')) {
            const cls = compact
                ? "text-lg font-black text-cp-yellow mb-2 uppercase tracking-wider"
                : "text-3xl font-black text-cp-yellow mb-6 uppercase tracking-wider";
            return <h1 key={index} className={cls}>{processInline(line.replace('# ', ''))}</h1>;
        }

        // Horizontal Rule — skip if the next non-empty line is an ## header (it will add its own)
        if (trimmedLine === '---' || trimmedLine === '***') {
            const nextNonEmpty = nextNonEmptyLine(lines, index + 1);
            if (nextNonEmpty?.startsWith('## ')) return null;
            const cls = compact ? "border-zinc-800 my-2" : "border-zinc-800 my-6";
            return <hr key={index} className={cls} />;
        }

        // List items (Unordered)
        // Matches "- ", "* ", "+ " at start of line
        if (trimmedLine.startsWith('- ') || trimmedLine.startsWith('* ') || trimmedLine.startsWith('+ ')) {
            // Remove the bullet char and any following space
            const content = trimmedLine.replace(/^[-*+]\s+/, '');

            const margin = compact ? "ml-2 mb-1" : "ml-6 mb-2";
            const textColor = compact ? "text-zinc-300" : "text-zinc-300";

            return (
                <div key={index} className={margin}>
                    <span className="text-cp-yellow mr-2 text-xs align-middle">●</span>
                    <span className={`${textColor} leading-relaxed`}>{processInline(content)}</span>
                </div>
            );
        }

        // Numbered lists
        if (/^\d+\.\s*\S/.test(trimmedLine)) {
            const numberMatch = trimmedLine.match(/^\d+\./);
            const number = numberMatch ? numberMatch[0] : '';
            const content = trimmedLine.replace(/^\d+\.\s*/, '');

            const margin = compact ? "ml-2 mb-1" : "ml-6 mb-2";
            const textColor = compact ? "text-zinc-300" : "text-zinc-300";

            return (
                <div key={index} className={margin}>
                    <span className="text-cp-yellow font-bold mr-2">{number}</span>
                    <span className={`${textColor} leading-relaxed`}>{processInline(content)}</span>
                </div>
            );
        }

        // Empty lines
        if (trimmedLine === '') {
            return <div key={index} className={compact ? "h-1.5" : "h-3"}></div>;
        }

        // Standard paragraph
        const pClass = compact
            ? "text-zinc-300 mb-1 leading-relaxed"
            : "text-zinc-400 mb-2 leading-relaxed";

        return <p key={index} className={pClass}>{processInline(line)}</p>;
};

// Helper to handle inline code, **bold**, and *italic*
const processInline = (text: string): React.ReactNode => {
    // First split on inline code `...` to avoid conflict with bold/italic
    const codeParts = text.split(/(`[^`]+`)/g);
    if (codeParts.length > 1) {
        return (
            <React.Fragment>
                {codeParts.map((part, i) => {
                    if (part.startsWith('`') && part.endsWith('`') && part.length >= 3) {
                        return (
                            <code key={`code-${i}`} className="bg-zinc-800 text-cp-yellow px-1 py-0.5 rounded text-sm font-mono">
                                {part.slice(1, -1)}
                            </code>
                        );
                    }
                    return processBoldItalic(part, i);
                })}
            </React.Fragment>
        );
    }
    return processBoldItalic(text, 0);
};

const processBoldItalic = (text: string, keyOffset: number): React.ReactNode => {
    // Split by **bold** (closed) or **unclosed bold to end of string
    const boldParts = text.split(/(\*\*.*?\*\*|\*\*[^*]+$)/g);

    return (
        <React.Fragment key={`bold-frag-${keyOffset}`}>
            {boldParts.map((part, i) => {
                // Handle Bold (closed or unclosed)
                if (part.startsWith('**') && part.length >= 3) {
                    const inner = part.endsWith('**') && part.length >= 4 ? part.slice(2, -2) : part.slice(2);
                    return <strong key={`bold-${keyOffset}-${i}`} className="text-white font-bold">{inner}</strong>;
                }

                // Handle Italic within non-bold text
                const italicParts = part.split(/(\*[^*]+?\*)/g);

                return (
                    <React.Fragment key={`frag-${keyOffset}-${i}`}>
                        {italicParts.map((subPart, j) => {
                            if (subPart.startsWith('*') && subPart.length >= 3 && subPart.endsWith('*')) {
                                const innerContent = subPart.slice(1, -1);
                                if (innerContent.trim() === innerContent && innerContent !== '') {
                                    return <em key={`italic-${keyOffset}-${i}-${j}`} className="text-zinc-200 font-semibold not-italic">{innerContent}</em>;
                                }
                            }
                            return subPart;
                        })}
                    </React.Fragment>
                );
            })}
        </React.Fragment>
    );
};

export default React.memo(MarkdownRenderer);
