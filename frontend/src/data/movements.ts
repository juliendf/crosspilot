

export type MovementCategory = 'carries' | 'jumps' | 'pulls' | 'pushes' | 'ground' | 'machines';

export interface Movement {
    id: string;
    name: string;
    category: MovementCategory;
    iconName: string; // Changed from icon to iconName
    description: string;
    color: string;
}

export const MOVEMENTS: Movement[] = [
    // Carries
    {
        id: 'farmer_carry',
        name: 'Farmer Carry',
        category: 'carries',
        iconName: 'Dumbbell',
        description: 'Grip strength and core stability under load',
        color: 'from-blue-500 to-blue-600'
    },
    {
        id: 'sandbag_carry',
        name: 'Sandbag Carry',
        category: 'carries',
        iconName: 'Dumbbell',
        description: 'Awkward object carry for functional strength',
        color: 'from-blue-400 to-blue-500'
    },

    // Jumps
    {
        id: 'burpee_broad_jump',
        name: 'Burpee Broad Jump',
        category: 'jumps',
        iconName: 'Zap',
        description: 'Explosive power and cardiovascular endurance',
        color: 'from-yellow-500 to-orange-500'
    },
    {
        id: 'box_jumps',
        name: 'Box Jumps',
        category: 'jumps',
        iconName: 'Zap',
        description: 'Plyometric power and landing mechanics',
        color: 'from-yellow-400 to-orange-400'
    },

    // Pulls
    {
        id: 'sled_pull',
        name: 'Sled Pull',
        category: 'pulls',
        iconName: 'Anchor',
        description: 'Posterior chain strength and pulling power',
        color: 'from-green-500 to-emerald-600'
    },
    // Machines
    {
        id: 'ski_erg',
        name: 'Ski Erg',
        category: 'machines',
        iconName: 'Wind',
        description: 'Upper body power and core endurance',
        color: 'from-cyan-500 to-blue-600'
    },
    {
        id: 'rowing',
        name: 'Rowing',
        category: 'machines',
        iconName: 'Waves',
        description: 'Full body pulling and cardiovascular capacity',
        color: 'from-cyan-400 to-blue-500'
    },

    // Pushes
    {
        id: 'sled_push',
        name: 'Sled Push',
        category: 'pushes',
        iconName: 'Target',
        description: 'Leg drive and horizontal pushing power',
        color: 'from-red-500 to-rose-600'
    },
    {
        id: 'wall_balls',
        name: 'Wall Balls',
        category: 'pushes',
        iconName: 'Target',
        description: 'Squat depth and overhead throwing accuracy',
        color: 'from-red-400 to-rose-500'
    },

    // Ground Work
    {
        id: 'burpees',
        name: 'Burpees',
        category: 'ground',
        iconName: 'Activity',
        description: 'Full body conditioning and ground-to-standing',
        color: 'from-purple-500 to-violet-600'
    },
    {
        id: 'sandbag_lunges',
        name: 'Sandbag Lunges',
        category: 'ground',
        iconName: 'Activity',
        description: 'Single leg strength and balance under load',
        color: 'from-purple-400 to-violet-500'
    }
];

export const CATEGORY_LABELS: Record<MovementCategory, string> = {
    carries: 'Carries',
    jumps: 'Jumps & Plyometrics',
    pulls: 'Pulls',
    pushes: 'Pushes',
    ground: 'Ground Work',
    machines: 'Machines'
};
