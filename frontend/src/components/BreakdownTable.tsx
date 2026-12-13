import React from 'react';

interface BreakdownRow {
    label: string;
    generations: number;
    regenerations: number;
    rate: number;
}

interface BreakdownTableProps {
    title: string;
    rows: BreakdownRow[];
}

const BreakdownTable: React.FC<BreakdownTableProps> = ({ title, rows }) => {
    if (rows.length === 0) {
        return (
            <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-6">
                <h3 className="text-sm font-bold text-zinc-300 uppercase tracking-wider mb-4">{title}</h3>
                <p className="text-zinc-500 text-sm text-center py-4">No data yet.</p>
            </div>
        );
    }

    return (
        <div className="bg-zinc-900 border border-zinc-800 rounded-xl overflow-hidden">
            <div className="p-4 border-b border-zinc-800">
                <h3 className="text-sm font-bold text-zinc-300 uppercase tracking-wider">{title}</h3>
            </div>
            <div className="overflow-x-auto">
                <table className="w-full text-sm text-left text-zinc-400">
                    <thead className="bg-zinc-950 text-zinc-500 text-xs uppercase">
                        <tr>
                            <th className="px-4 py-3">Label</th>
                            <th className="px-4 py-3 text-right">Generations</th>
                            <th className="px-4 py-3 text-right">Regenerations</th>
                            <th className="px-4 py-3 text-right">Rate</th>
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-800">
                        {rows.map((row) => (
                            <tr key={row.label} className="hover:bg-zinc-800/40 transition-colors">
                                <td className="px-4 py-3 font-medium text-zinc-200 capitalize">{row.label}</td>
                                <td className="px-4 py-3 text-right">{row.generations}</td>
                                <td className="px-4 py-3 text-right text-cp-yellow">{row.regenerations}</td>
                                <td className="px-4 py-3 text-right">
                                    <span className={`font-bold ${row.rate > 0.5 ? 'text-red-400' : row.rate > 0.25 ? 'text-amber-400' : 'text-lime-400'}`}>
                                        {(row.rate * 100).toFixed(1)}%
                                    </span>
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </div>
    );
};

export default BreakdownTable;
