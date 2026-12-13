export const EQUIPMENT_CATEGORIES = {
    Machines: ['Ski Erg', 'Row Erg', 'Bike Erg', 'Air Bike', 'Treadmill'],
    Weights: ['Dumbbells', 'Kettlebells', 'Wall Balls', 'Sandbags', 'Sled', 'Barbell & Plates'],
    'Bodyweight/Misc': ['Pull-up Bar', 'Box', 'Jump Rope'],
    Environment: ['Wall Ball Target', 'Running Track/Area', 'Open Floor Space (20m+)'],
};

export const ALL_EQUIPMENT = Object.values(EQUIPMENT_CATEGORIES).flat();
