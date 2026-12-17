import { useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import { UserCircle, Save, Monitor, Smartphone, Globe, XCircle, LogIn } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { authApi } from '../api/auth';
import Card from '../components/ui/Card';
import Input from '../components/ui/Input';
import Button from '../components/ui/Button';
import Badge from '../components/ui/Badge';
import { formatDate, formatDateTime } from '../lib/utils';

export default function ProfilePage() {
  const { user, refreshUser } = useAuth();
  const toast = useToast();
  const [name, setName] = useState(user?.name || '');
  const [saving, setSaving] = useState(false);
  const [currentId, setCurrentId] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [sessionsLoading, setSessionsLoading] = useState(true);

  useEffect(() => {
    refreshUser().catch(err => toast.error("Profile unavailable", err.message));
    authApi
      .sessions()
      .then((data) => {
        setSessions(data.sessions || []);
        setCurrentId(data.currentId);
      })
      .catch(err => toast.error('Sessions unavailable', err.message))
      .finally(() => setSessionsLoading(false));
  }, [refreshUser, toast]);

  const initials = (user?.name || 'U')
    .split(' ')
    .map((p) => p[0])
    .filter(Boolean)
    .slice(0, 2)
    .join('')
    .toUpperCase();

  const saveProfile = async () => {
    if (!name.trim()) {
      toast.error('Name is required');
      return;
    }
    setSaving(true);
    try {
      await authApi.updateProfile({ name: name.trim() });
      await refreshUser();
      toast.success('Profile updated', 'Your name was saved.');
    } catch (err) {
      toast.error('Update failed', err.message);
    } finally {
      setSaving(false);
    }
  };

  const revokeSession = async (sessionId) => {
    try {
      await authApi.revokeSession(sessionId);
      setSessions(prev => prev.filter(s => s.id !== sessionId));
      toast.success('Session revoked', 'That device will need to sign in again.');
    } catch (err) {
      toast.error('Could not revoke session', err.message);
    }
  };

  const deviceIcon = (ua) => {
    const u = (ua || '').toLowerCase();
    if (u.includes('iphone') || u.includes('ipad') || u.includes('android')) return <Smartphone className="h-4 w-4" />;
    if (u.includes('mac') || u.includes('windows') || u.includes('linux')) return <Monitor className="h-4 w-4" />;
    return <Globe className="h-4 w-4" />;
  };

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <div>
        <h1 className="flex items-center gap-3 text-2xl font-extrabold text-ink sm:text-3xl">
          <UserCircle className="h-7 w-7 text-accent-soft" />
          Profile
        </h1>
        <p className="mt-1 text-sm text-muted">Manage your personal information and active sessions.</p>
      </div>

      {/* Profile card */}
      <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}>
        <Card className="p-6">
          <div className="flex items-center gap-4">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-accent text-xl font-bold text-white shadow-lg shadow-accent/30">
              {initials}
            </div>
            <div>
              <h2 className="text-lg font-bold text-ink">{user?.name}</h2>
              <p className="text-sm text-muted">{user?.email}</p>
            </div>
          </div>

          <div className="mt-6 space-y-5">
            <Input
              id="profile-name"
              label="Display name"
              placeholder="Your name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <Input
              id="profile-email"
              label="Email"
              value={user?.email || ''}
              disabled
              className="opacity-60"
            />
            <div className="grid grid-cols-2 gap-4 text-sm">
              <div className="rounded-xl border border-line bg-surface/50 p-4">
                <p className="text-xs font-medium uppercase tracking-wider text-muted">Member since</p>
                <p className="mt-1 font-semibold text-ink">{formatDate(user?.createdAt)}</p>
              </div>
              <div className="rounded-xl border border-line bg-surface/50 p-4">
                <p className="text-xs font-medium uppercase tracking-wider text-muted">Projects</p>
                <p className="mt-1 font-semibold text-ink">{user?.projectCount ?? 0}</p>
              </div>
            </div>
            <div className="flex justify-end border-t border-line pt-5">
              <Button onClick={saveProfile} loading={saving}>
                <Save className="h-4 w-4" /> Save profile
              </Button>
            </div>
          </div>
        </Card>
      </motion.div>

      {/* Sessions */}
      <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.08 }}>
        <Card className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="font-bold text-ink">Active sessions</h2>
              <p className="text-xs text-muted">Devices currently signed into your account.</p>
            </div>
            <Badge tone="blue">{sessions.length} active</Badge>
          </div>

          {sessionsLoading ? (
            <div className="space-y-3">
              {[1, 2].map((i) => (
                <div key={i} className="h-16 animate-shimmer rounded-xl bg-gradient-to-r from-track via-line to-track bg-[length:200%_100%]" />
              ))}
            </div>
          ) : sessions.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-8 text-center">
              <LogIn className="h-6 w-6 text-muted" />
              <p className="text-sm text-muted">No active sessions found.</p>
            </div>
          ) : (
            <div className="space-y-3">
              {sessions.map((session) => (
                <div
                  key={session.id}
                  className="flex items-center justify-between gap-4 rounded-xl border border-line bg-surface/50 p-4"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-inset text-muted">
                      {deviceIcon(session.userAgent)}
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-ink">
                        {session.userAgent ? session.userAgent.split('(')[0].trim().slice(0, 60) : 'Unknown device'}
                      </p>
                      <p className="text-xs text-muted">
                        {session.ip || 'Unknown IP'} · Last seen {formatDateTime(session.lastSeen)}
                      </p>
                    </div>
                  </div>
                  {session.id === currentId ? (
                    <Badge tone="green">This device</Badge>
                  ) : (
                    <button
                      onClick={() => revokeSession(session.id)}
                      className="shrink-0 rounded-lg p-2 text-muted transition-colors hover:bg-rose-500/10 hover:text-rose-800"
                      title="Revoke session"
                    >
                      <XCircle className="h-4 w-4" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      </motion.div>
    </div>
  );
}
