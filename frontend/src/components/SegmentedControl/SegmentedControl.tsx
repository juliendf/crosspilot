import React, { useRef } from 'react';

type Option = { key: string; label: string };

export default function SegmentedControl({
    options,
    value,
    onChange,
    className,
}: {
    options: Option[];
    value: string;
    onChange: (k: string) => void;
    className?: string;
}) {
    const containerRef = useRef<HTMLDivElement | null>(null);

    const handleKeyDown = (e: React.KeyboardEvent, idx: number) => {
        if (e.key === 'ArrowRight') {
            const next = (idx + 1) % options.length;
            onChange(options[next].key);
            (containerRef.current?.querySelectorAll<HTMLButtonElement>('button')[next])?.focus();
        } else if (e.key === 'ArrowLeft') {
            const prev = (idx - 1 + options.length) % options.length;
            onChange(options[prev].key);
            (containerRef.current?.querySelectorAll<HTMLButtonElement>('button')[prev])?.focus();
        }
    };

    return (
        <div
            ref={containerRef}
            role="tablist"
            aria-label="Workout controls"
            className={`w-full inline-flex bg-zinc-900 border border-zinc-800 rounded-xl overflow-hidden ${className || ''}`}
        >
            {options.map((o, idx) => (
                <button
                    key={o.key}
                    role="tab"
                    aria-selected={value === o.key}
                    onClick={() => onChange(o.key)}
                    onKeyDown={(e) => handleKeyDown(e, idx)}
                    className={`flex-1 px-3 py-2 text-sm font-bold uppercase tracking-wide transition-colors focus:outline-none text-center ${
                        value === o.key
                            ? 'bg-cp-yellow text-black'
                            : 'text-zinc-400 hover:text-white hover:bg-zinc-800'
                    }`}
                >
                    {o.label}
                </button>
            ))}
        </div>
    );
}
