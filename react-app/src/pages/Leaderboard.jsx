import { useState, useEffect, useMemo } from 'react';
import Footer from '../components/Footer';
import { API_BASE_URL } from '../config';
import { useAuth } from '../context/AuthContext';

const PAGE_SIZE = 10;

const formatRating = (rating, rd) => {
  const rounded = Math.round(Number(rating ?? 1000));
  return Number(rd ?? 350) > 110 ? `${rounded}?` : String(rounded);
};

const Leaderboard = () => {
  const { isLoggedIn, user } = useAuth();
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [page, setPage] = useState(0);

  useEffect(() => {
    let active = true;
    const fetchRatings = async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/ratings`);
        if (!res.ok) {
          throw new Error('Failed to load club leaderboard.');
        }
        const data = await res.json();
        if (active) {
          setMembers(Array.isArray(data) ? data : []);
          setError('');
        }
      } catch (err) {
        if (active) {
          setError(err.message || 'Could not load club leaderboard.');
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };
    fetchRatings();
    return () => {
      active = false;
    };
  }, []);

  const rankedMembers = useMemo(
    () =>
      members.map((m, idx) => ({
        id: m.id,
        rank: idx + 1,
        name: m.name || 'Club Member',
        rating: m.iitk_rating ?? 1000,
        rd: m.iitk_rd ?? 350,
      })),
    [members]
  );

  const totalPages = Math.max(1, Math.ceil(rankedMembers.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const startIdx = safePage * PAGE_SIZE;
  const visibleMembers = rankedMembers.slice(startIdx, startIdx + PAGE_SIZE);

  const currentUserEntry = useMemo(() => {
    if (!isLoggedIn || !user) return null;
    if (user.id !== null && user.id !== undefined) {
      const byId = rankedMembers.find((m) => m.id === user.id);
      if (byId) return byId;
    }
    return null;
  }, [isLoggedIn, user, rankedMembers]);

  const isCurrentUserVisible = Boolean(
    currentUserEntry && visibleMembers.some((m) => m.id === currentUserEntry.id)
  );

  return (
    <div className="min-h-screen text-on-surface pt-4 sm:pt-6 font-sans relative">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 pb-20 relative">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-end justify-between border-b border-outline-variant/10 pb-8 mb-10 gap-6">
          <div>
            <div className="text-[11px] font-label uppercase tracking-[0.22em] text-primary font-bold mb-2">
              Official IITK Chess Club Rankings
            </div>
            <h1 className="text-4xl font-serif leading-tight text-on-surface sm:text-5xl">
              Leaderboard
            </h1>
            <p className="mt-3 text-sm font-light leading-relaxed text-on-surface-variant/80 max-w-xl">
              Club standings calculated exclusively from IIT Kanpur tournaments using the Glicko-2 rating system.
            </p>
          </div>

          {rankedMembers.length > 0 && (
            <div className="flex items-center gap-3 shrink-0">
              <button
                type="button"
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                disabled={safePage === 0}
                aria-label="Previous 10"
                className="w-10 h-10 rounded-xl bg-surface-container-low border border-outline-variant/25 hover:border-primary/50 text-on-surface hover:text-primary flex items-center justify-center transition-colors disabled:opacity-35 disabled:pointer-events-none cursor-pointer"
              >
                <span className="material-symbols-outlined text-xl">chevron_left</span>
              </button>
              <span className="text-xs font-mono text-on-surface-variant px-2">
                {startIdx + 1}–{Math.min(startIdx + PAGE_SIZE, rankedMembers.length)} of {rankedMembers.length}
              </span>
              <button
                type="button"
                onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                disabled={safePage >= totalPages - 1}
                aria-label="Next 10"
                className="w-10 h-10 rounded-xl bg-surface-container-low border border-outline-variant/25 hover:border-primary/50 text-on-surface hover:text-primary flex items-center justify-center transition-colors disabled:opacity-35 disabled:pointer-events-none cursor-pointer"
              >
                <span className="material-symbols-outlined text-xl">chevron_right</span>
              </button>
            </div>
          )}
        </div>

        {/* Content */}
        {loading ? (
          <div className="flex justify-center py-20">
            <div className="w-12 h-12 rounded-full border-4 border-primary/20 border-t-primary animate-spin"></div>
          </div>
        ) : error ? (
          <div className="bg-red-950/20 border border-red-900/40 rounded-2xl p-8 text-center text-sm text-red-300">
            {error}
          </div>
        ) : rankedMembers.length === 0 ? (
          <div className="bg-surface-container-low border border-outline-variant/15 rounded-2xl p-12 text-center text-sm text-on-surface-variant">
            No rated members yet.
          </div>
        ) : (
          <div className="bg-surface-container-low border border-outline-variant/20 rounded-2xl overflow-hidden shadow-xl">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-[#151515] border-b border-outline-variant/15 text-[10px] font-mono uppercase tracking-widest text-on-surface-variant">
                    <th className="py-4 px-6 w-24 text-center">Rank</th>
                    <th className="py-4 px-6">Name</th>
                    <th className="py-4 px-6 text-right w-36">Rating</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-outline-variant/10 text-sm">
                  {visibleMembers.map((member) => {
                    const isMe = currentUserEntry?.id === member.id;
                    return (
                      <tr
                        key={member.id}
                        className={
                          isMe
                            ? 'bg-primary/15 border-l-2 border-l-primary transition-colors'
                            : 'hover:bg-surface-container/30 transition-colors'
                        }
                      >
                        <td className="py-4 px-6 text-center font-mono font-bold text-primary">
                          #{member.rank}
                        </td>
                        <td className="py-4 px-6">
                          <div className="flex items-center gap-2.5">
                            <span className={`font-semibold ${isMe ? 'text-primary' : 'text-on-surface'}`}>
                              {member.name}
                            </span>
                            {isMe && (
                              <span className="px-2 py-0.5 rounded bg-primary text-[#3c2f00] text-[9px] font-mono font-bold uppercase tracking-wider">
                                You
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-4 px-6 text-right font-mono font-bold text-primary">
                          {formatRating(member.rating, member.rd)}
                        </td>
                      </tr>
                    );
                  })}

                  {/* Pinned Current Member Row when outside the current 10 */}
                  {currentUserEntry && !isCurrentUserVisible && (
                    <>
                      <tr className="bg-[#121212]">
                        <td colSpan={3} className="py-1.5 px-6 text-center text-xs font-mono tracking-[0.4em] text-on-surface-variant/40">
                          •••
                        </td>
                      </tr>
                      <tr className="bg-primary/15 border-t border-primary/30">
                        <td className="py-4 px-6 text-center font-mono font-bold text-primary">
                          #{currentUserEntry.rank}
                        </td>
                        <td className="py-4 px-6">
                          <div className="flex items-center gap-2.5">
                            <span className="font-semibold text-primary">
                              {currentUserEntry.name}
                            </span>
                            <span className="px-2 py-0.5 rounded bg-primary text-[#3c2f00] text-[9px] font-mono font-bold uppercase tracking-wider">
                              You
                            </span>
                          </div>
                        </td>
                        <td className="py-4 px-6 text-right font-mono font-bold text-primary">
                          {formatRating(currentUserEntry.rating, currentUserEntry.rd)}
                        </td>
                      </tr>
                    </>
                  )}
                </tbody>
              </table>
            </div>

            {/* Bottom Pagination Controls */}
            {totalPages > 1 && (
              <div className="px-6 py-4 bg-surface-container/40 border-t border-outline-variant/10 flex items-center justify-between text-xs">
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                  disabled={safePage === 0}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-surface-container border border-outline-variant/20 hover:border-primary/40 text-on-surface hover:text-primary font-bold uppercase tracking-wider transition-colors disabled:opacity-35 disabled:pointer-events-none cursor-pointer"
                >
                  <span className="material-symbols-outlined text-base">chevron_left</span>
                  Prev 10
                </button>
                <span className="font-mono text-on-surface-variant">
                  Page {safePage + 1} / {totalPages}
                </span>
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                  disabled={safePage >= totalPages - 1}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-surface-container border border-outline-variant/20 hover:border-primary/40 text-on-surface hover:text-primary font-bold uppercase tracking-wider transition-colors disabled:opacity-35 disabled:pointer-events-none cursor-pointer"
                >
                  Next 10
                  <span className="material-symbols-outlined text-base">chevron_right</span>
                </button>
              </div>
            )}
          </div>
        )}
      </div>
      <Footer />
    </div>
  );
};

export default Leaderboard;
