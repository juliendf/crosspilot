import React, { useState, useEffect } from 'react';
import { UserProfile } from '../types';
import { X } from 'lucide-react';
import Button from './Button';

interface EditUserModalProps {
    isOpen: boolean;
    onClose: () => void;
    user: UserProfile | null;
    onSave: (userId: string, data: Partial<UserProfile>) => Promise<void>;
}

const EditUserModal: React.FC<EditUserModalProps> = ({
    isOpen,
    onClose,
    user,
    onSave
}) => {
    const [editForm, setEditForm] = useState<Partial<UserProfile>>({});
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (user) {
            setEditForm({
                name: user.name,
                tier: user.tier,
                fitness_level: user.fitness_level,
                role: user.role || 'user'
            });
        } else {
            setEditForm({});
        }
    }, [user]);

    if (!isOpen || !user) return null;

    const handleSave = async () => {
        setSaving(true);
        setError(null);
        try {
            await onSave(user.id!, editForm);
            onClose();
        } catch (error) {
            console.error(error);
            setError('Failed to update user. Please try again.');
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-sm z-[100] flex items-center justify-center p-4">
            <div className="bg-zinc-900 border border-zinc-800 rounded-xl w-full max-w-2xl overflow-hidden shadow-2xl max-h-[90vh] flex flex-col animate-in fade-in zoom-in duration-200">
                <div className="flex items-center justify-between p-4 border-b border-zinc-800 bg-zinc-900/50">
                    <h3 className="text-lg font-bold text-white">Edit User: {user.name}</h3>
                    <button onClick={onClose} className="text-zinc-400 hover:text-white transition-colors p-1 hover:bg-zinc-800 rounded-full">
                        <X size={20} />
                    </button>
                </div>

                <div className="p-6 overflow-y-auto space-y-6">
                    {/* Basic Info */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        <div>
                            <label className="block text-sm text-zinc-400 mb-1">Email</label>
                            <input
                                type="text"
                                value={user.email || ''}
                                disabled
                                className="w-full bg-zinc-900 border border-zinc-800 rounded px-3 py-2 text-zinc-500 cursor-not-allowed"
                            />
                        </div>
                        <div>
                            <label className="block text-sm text-zinc-400 mb-1">Name</label>
                            <input
                                type="text"
                                value={editForm.name || ''}
                                onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                                maxLength={100}
                                className="w-full bg-zinc-950 border border-zinc-700 rounded px-3 py-2 text-white focus:border-cp-yellow focus:outline-none focus:ring-1 focus:ring-cp-yellow"
                            />
                        </div>
                        <div>
                            <label className="block text-sm text-zinc-400 mb-1">Role</label>
                            <select
                                value={editForm.role || 'user'}
                                onChange={(e) => setEditForm({ ...editForm, role: e.target.value as UserProfile['role'] })}
                                className="w-full bg-zinc-950 border border-zinc-700 rounded px-3 py-2 text-white focus:border-cp-yellow focus:outline-none focus:ring-1 focus:ring-cp-yellow"
                            >
                                <option value="user">User</option>
                                <option value="admin">Admin</option>
                            </select>
                        </div>
                        <div>
                            <label className="block text-sm text-zinc-400 mb-1">Tier</label>
                            <select
                                value={editForm.tier || 'free'}
                                onChange={(e) => setEditForm({ ...editForm, tier: e.target.value as UserProfile['tier'] })}
                                className="w-full bg-zinc-950 border border-zinc-700 rounded px-3 py-2 text-white focus:border-cp-yellow focus:outline-none focus:ring-1 focus:ring-cp-yellow"
                            >
                                <option value="free">Free</option>
                                <option value="premium">Premium</option>
                                <option value="elite">Elite</option>
                            </select>
                        </div>
                        <div>
                            <label className="block text-sm text-zinc-400 mb-1">Fitness Level</label>
                            <select
                                value={editForm.fitness_level || 'Intermediate'}
                                onChange={(e) => setEditForm({ ...editForm, fitness_level: e.target.value as UserProfile['fitness_level'] })}
                                className="w-full bg-zinc-950 border border-zinc-700 rounded px-3 py-2 text-white focus:border-cp-yellow focus:outline-none focus:ring-1 focus:ring-cp-yellow"
                            >
                                <option value="Beginner">Beginner</option>
                                <option value="Intermediate">Intermediate</option>
                                <option value="Advanced">Advanced</option>
                                <option value="Pro">Pro</option>
                            </select>
                        </div>
                    </div>

                    {error && (
                        <div className="bg-red-500/10 border border-red-500/20 rounded p-3 text-sm text-red-200">
                            {error}
                        </div>
                    )}
                </div>

                <div className="flex items-center justify-end gap-3 p-4 border-t border-zinc-800 bg-zinc-900/50">
                    <Button variant="secondary" onClick={onClose}>Cancel</Button>
                    <Button onClick={handleSave} disabled={saving}>
                        {saving ? 'Saving...' : 'Save Changes'}
                    </Button>
                </div>
            </div>
        </div>
    );
};

export default EditUserModal;
