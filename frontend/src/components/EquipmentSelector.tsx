import React from 'react';
import { EQUIPMENT_CATEGORIES, ALL_EQUIPMENT } from '../data/equipment';

interface EquipmentSelectorProps {
    selected: string[];
    onChange: (selected: string[]) => void;
}

const EquipmentSelector: React.FC<EquipmentSelectorProps> = ({ selected, onChange }) => {

    const toggleEquipment = (item: string) => {
        if (selected.includes(item)) {
            onChange(selected.filter((i) => i !== item));
        } else {
            onChange([...selected, item]);
        }
    };

    const toggleCategory = (categoryItems: string[]) => {
        const allSelected = categoryItems.every(item => selected.includes(item));

        if (allSelected) {
            // Deselect all in category
            onChange(selected.filter(item => !categoryItems.includes(item)));
        } else {
            // Select all in category
            const newSelected = [...selected];
            categoryItems.forEach(item => {
                if (!newSelected.includes(item)) {
                    newSelected.push(item);
                }
            });
            onChange(newSelected);
        }
    };

    return (
        <div className="space-y-6 p-6 bg-zinc-900/50 rounded-2xl border border-zinc-800">
            <div className="flex justify-between items-center border-b border-zinc-800 pb-4">
                <h3 className="text-lg font-bold text-white flex items-center gap-2">
                    Equipment Available
                </h3>
                <div className="flex items-center gap-3">
                    <button
                        onClick={() => onChange([])}
                        className={`text-xs font-bold uppercase tracking-wider transition-colors ${selected.length === 0 ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        title="Deselect all equipment"
                    >
                        Body Weight
                    </button>
                    <div className="w-px h-3 bg-zinc-800"></div>
                    <button
                        onClick={() => onChange(ALL_EQUIPMENT)}
                        className={`text-xs font-bold uppercase tracking-wider transition-colors ${selected.length === ALL_EQUIPMENT.length ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        title="Select all equipment"
                    >
                        All Equipment
                    </button>
                </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-8">
                {Object.entries(EQUIPMENT_CATEGORIES).map(([category, items]) => {
                    const isCategoryFull = items.every(item => selected.includes(item));

                    return (
                        <div key={category} className="space-y-3">
                            <div className="flex justify-between items-end">
                                <h4 className="text-sm font-semibold text-zinc-300 uppercase tracking-wide">{category}</h4>
                                <button
                                    onClick={() => toggleCategory(items)}
                                    className="text-[10px] font-bold text-zinc-600 hover:text-zinc-300 transition-colors uppercase tracking-widest"
                                >
                                    {isCategoryFull ? 'None' : 'All'}
                                </button>
                            </div>
                            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                                {items.map((item) => (
                                    <button
                                        key={item}
                                        onClick={() => toggleEquipment(item)}
                                        className={`
                        relative px-2 py-2.5 rounded-lg text-xs font-semibold text-center transition-all duration-200 border
                        ${selected.includes(item)
                                                ? 'bg-cp-yellow text-black border-cp-yellow shadow-[0_0_10px_rgba(250,204,21,0.2)]'
                                                : 'bg-zinc-950 text-zinc-500 border-zinc-800 hover:border-zinc-600 hover:text-zinc-300'
                                            }`}
                                    >
                                        {item}
                                    </button>
                                ))}
                            </div>
                        </div>
                    );
                })}
            </div>
        </div>
    );
};

export default EquipmentSelector;
