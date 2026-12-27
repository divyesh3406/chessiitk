import { useState, useEffect, useMemo, useCallback } from 'react';
import { Link, useParams } from 'react-router-dom';
import Footer from '../components/Footer';
import { API_BASE_URL } from '../config';
import { useAuth } from '../context/AuthContext';
import { globalCache } from '../utils/cache';

const RESULT_OPTIONS = [
  { value: '*', label: 'Pending' },
  { value: '1-0', label: '1 - 0' },
  { value: '1/2-1/2', label: '½ - ½' },
  { value: '0-1', label: '0 - 1' },
  { value: '1-0F', label: '1 - 0F' },
  { value: '0-1F', label: '0 - 1F' },
  { value: '0-0F', label: '0 - 0F' },
];

const BYE_OPTIONS = [
  { value: 'BYE', label: '1.0 BYE' },
  { value: 'HALF_BYE', label: '0.5 BYE' },
  { value: 'ZERO_BYE', label: '0.0 BYE' },
];

const downloadCsv = (filename, headers, rows) => {
  const escapeCell = (val) => {
    const str = String(val ?? '');
    if (/[",\n\r]/.test(str)) {
      return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
  };
  const csvContent = [
    headers.map(escapeCell).join(','),
    ...rows.map((row) => row.map(escapeCell).join(',')),
  ].join('\n');
  const blob = new Blob([`\uFEFF${csvContent}`], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', filename);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
};

const formatResultBadge = (result) => {
  switch (result) {
    case '1-0':
      return { text: '1 - 0', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' };
    case '0-1':
      return { text: '0 - 1', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30' };
    case '1/2-1/2':
      return { text: '½ - ½', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' };
    case '1-0F':
      return { text: '1 - 0F', cls: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25' };
    case '0-1F':
      return { text: '0 - 1F', cls: 'bg-sky-500/10 text-sky-400 border-sky-500/25' };
    case '0-0F':
      return { text: '0 - 0F', cls: 'bg-red-500/10 text-red-400 border-red-500/25' };
    case 'BYE':
      return { text: '1.0 BYE', cls: 'bg-primary/15 text-primary border-primary/30' };
    case 'HALF_BYE':
      return { text: '0.5 BYE', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' };
    case 'ZERO_BYE':
      return { text: '0.0 BYE', cls: 'bg-zinc-700/30 text-zinc-400 border-zinc-600/30' };
    default:
      return { text: 'vs', cls: 'bg-surface-container text-on-surface-variant border-outline-variant/20' };
  }
};

const formatDateRange = (startStr, endStr) => {
  if (!startStr) return '';
  try {
    const start = new Date(startStr);
    if (endStr) {
      const end = new Date(endStr);
      return `${start.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} – ${end.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}`;
    }
    return start.toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' });
  } catch {
    return startStr;
  }
};

const Pairings = () => {
  const { id } = useParams();
  const cleanEventId = String(id || '').replace('db-', '');
  const { isLoggedIn, token, user, logout } = useAuth();
  const isAdmin = Boolean(isLoggedIn && token && user?.is_admin);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [banner, setBanner] = useState(null); // { type: 'success'|'error', text: string }

  const [eventInfo, setEventInfo] = useState(null);
  const [config, setConfig] = useState({
    system_type: 'fide_dutch',
    total_rounds: 5,
    current_round: 0,
    initial_color: 'W',
    status: 'setup',
  });
  const [players, setPlayers] = useState([]);
  const [rounds, setRounds] = useState([]);
  const [standings, setStandings] = useState([]);

  const [selectedRoundNum, setSelectedRoundNum] = useState(null);
  const [activeView, setActiveView] = useState('pairings'); // 'pairings' | 'standings' | 'players'
  const [searchQuery, setSearchQuery] = useState('');

  // Admin state
  const [regCount, setRegCount] = useState(null);
  const [busyAction, setBusyAction] = useState('');
  const [configForm, setConfigForm] = useState({ total_rounds: 5, initial_color: 'W' });

  // Inline player edit state
  const [editingPlayerId, setEditingPlayerId] = useState(null);
  const [editPlayerForm, setEditPlayerForm] = useState({});

  // Admin add player state (works even after registration deadline)
  const [showAddPlayerForm, setShowAddPlayerForm] = useState(false);
  const [addPlayerForm, setAddPlayerForm] = useState({ name: '', email: '', roll_no: '', chess_username: '' });

  // Unrated tournament final winners state
  const [publishedWinners, setPublishedWinners] = useState([]);
  const [winnerRows, setWinnerRows] = useState([
    { rank: '1', name: '', roll_no: '', score: '' },
    { rank: '2', name: '', roll_no: '', score: '' },
    { rank: '3', name: '', roll_no: '', score: '' },
  ]);
  const [savingWinners, setSavingWinners] = useState(false);

  const fetchPairingsData = useCallback(async (preserveRoundSelection = true) => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/events/${cleanEventId}/pairings`);
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || 'Failed to load tournament pairings.');
      }
      const data = await res.json();
      setEventInfo(data.event);
      setConfig(data.config);
      setConfigForm({
        total_rounds: data.config?.total_rounds ?? 5,
        initial_color: data.config?.initial_color || 'W',
      });
      setPlayers(data.players || []);
      setRounds(data.rounds || []);
      setStandings(data.standings || []);
      if (typeof data.registration_count === 'number') {
        setRegCount(data.registration_count);
      }

      if (data.event?.is_rated === false) {
        const wData = Array.isArray(data.published_winners) ? data.published_winners : [];
        const validRows = wData.filter((r) => r && String(r.name || '').trim() !== '');
        setPublishedWinners(validRows);
        if (validRows.length > 0) {
          setWinnerRows(
            validRows.map((r, idx) => ({
              rank: String(r.rank ?? idx + 1),
              name: String(r.name || ''),
              roll_no: String(r.roll_no || ''),
              score: String(r.score ?? ''),
            }))
          );
        }
      }

      const fetchedRounds = data.rounds || [];
      if (fetchedRounds.length > 0) {
        const latestNum = fetchedRounds[fetchedRounds.length - 1].round_number;
        setSelectedRoundNum((prev) => {
          if (preserveRoundSelection && prev && fetchedRounds.some((r) => r.round_number === prev)) {
            return prev;
          }
          return latestNum;
        });
      } else {
        setSelectedRoundNum(null);
      }
      setError('');
    } catch (err) {
      setError(err.message || 'Could not load pairings.');
    } finally {
      setLoading(false);
    }
  }, [cleanEventId]);

  useEffect(() => {
    let active = true;
    (async () => {
      if (active) {
        await fetchPairingsData(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [fetchPairingsData]);

  const showMessage = (type, text) => {
    setBanner({ type, text });
    setTimeout(() => {
      setBanner((cur) => (cur?.text === text ? null : cur));
    }, 5000);
  };

  const latestRoundNum = rounds.length > 0 ? rounds[rounds.length - 1].round_number : 0;
  const activeRoundObj = rounds.find((r) => r.round_number === selectedRoundNum) || null;

  const filteredBoards = useMemo(() => {
    if (!activeRoundObj) return [];
    const q = searchQuery.trim().toLowerCase();
    if (!q) return activeRoundObj.pairings || [];
    return (activeRoundObj.pairings || []).filter((b) => {
      const wName = (b.white?.name || '').toLowerCase();
      const wRoll = (b.white?.roll_no || '').toLowerCase();
      const bName = (b.black?.name || '').toLowerCase();
      const bRoll = (b.black?.roll_no || '').toLowerCase();
      return (
        wName.includes(q) ||
        wRoll.includes(q) ||
        bName.includes(q) ||
        bRoll.includes(q) ||
        String(b.board_number) === q
      );
    });
  }, [activeRoundObj, searchQuery]);

  const filteredStandings = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return standings;
    return standings.filter(
      (s) =>
        (s.name || '').toLowerCase().includes(q) ||
        (s.roll_no || '').toLowerCase().includes(q) ||
        (s.chess_username || '').toLowerCase().includes(q)
    );
  }, [standings, searchQuery]);

  const filteredPlayers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return players;
    return players.filter(
      (p) =>
        (p.name || '').toLowerCase().includes(q) ||
        (p.roll_no || '').toLowerCase().includes(q) ||
        (p.chess_username || '').toLowerCase().includes(q)
    );
  }, [players, searchQuery]);

  // --- ADMIN HANDLERS ---
  const parseAdminResponse = async (res, fallbackMessage) => {
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) {
      logout();
      throw new Error(data.error || data.msg || 'Session expired. Please log in again.');
    }
    if (!res.ok) {
      throw new Error(data.error || data.msg || fallbackMessage);
    }
    return data;
  };

  const handleSyncPlayers = async () => {
    setBusyAction('sync');
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/sync-players`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await parseAdminResponse(res, 'Sync failed.');
      showMessage('success', data.message);
      await fetchPairingsData(true);
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleSaveConfig = async (e) => {
    e.preventDefault();
    setBusyAction('config');
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/config`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          total_rounds: Number(configForm.total_rounds),
          initial_color: configForm.initial_color,
          system_type: 'fide_dutch',
        }),
      });
      const data = await parseAdminResponse(res, 'Failed to update configuration.');
      showMessage('success', data.message);
      await fetchPairingsData(true);
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleGenerateRound = async () => {
    setBusyAction('generate');
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/rounds/generate`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({}),
      });
      const data = await parseAdminResponse(res, 'Failed to generate round pairings.');
      showMessage('success', data.message);
      setActiveView('pairings');
      await fetchPairingsData(false); // auto-select newly generated round
      if (globalCache) globalCache.events = null;
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleUpdateBoard = async (roundNumber, boardId, payload) => {
    setBusyAction(`board-${boardId}`);
    try {
      const res = await fetch(
        `${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/rounds/${roundNumber}/boards/${boardId}`,
        {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify(payload),
        }
      );
      await parseAdminResponse(res, 'Failed to update board.');
      await fetchPairingsData(true);
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleDeleteLatestRound = async () => {
    if (!latestRoundNum) return;
    if (!window.confirm(`Delete Round ${latestRoundNum} pairings? This action cannot be undone.`)) return;
    setBusyAction('delete-round');
    try {
      const res = await fetch(
        `${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/rounds/${latestRoundNum}`,
        {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      const data = await parseAdminResponse(res, 'Failed to delete round.');
      showMessage('success', data.message);
      await fetchPairingsData(false);
      if (globalCache) globalCache.events = null;
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleReseedPlayers = async () => {
    setBusyAction('reseed');
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/reseed`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await parseAdminResponse(res, 'Failed to re-seed players.');
      showMessage('success', data.message);
      await fetchPairingsData(true);
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleSavePlayerEdit = async (playerId) => {
    setBusyAction(`player-${playerId}`);
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/players/${playerId}`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          ...editPlayerForm,
          rating: Number(editPlayerForm.rating || 0),
        }),
      });
      const data = await parseAdminResponse(res, 'Failed to update player.');
      setEditingPlayerId(null);
      showMessage('success', data.message);
      await fetchPairingsData(true);
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleDeletePlayer = async (player) => {
    if (!window.confirm(`Remove ${player.name} from the tournament roster?`)) return;
    setBusyAction(`del-player-${player.id}`);
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/players/${player.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await parseAdminResponse(res, 'Failed to remove player.');
      showMessage('success', data.message);
      if (eventInfo?.is_rated === false) {
        setPlayers((prev) => prev.filter((x) => x.id !== player.id));
        setRegCount((c) => (typeof c === 'number' ? Math.max(0, c - 1) : c));
      } else {
        await fetchPairingsData(true);
      }
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleApplyGlicko2Ratings = async () => {
    if (!window.confirm('Apply Glicko-2 IITK rating updates for all played games in this tournament? This can only be applied once.')) return;
    setBusyAction('apply-ratings');
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/apply-ratings`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await parseAdminResponse(res, 'Failed to apply Glicko-2 ratings.');
      showMessage('success', data.message);
      await fetchPairingsData(true);
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleWinnerFieldChange = (idx, field, value) => {
    setWinnerRows((prev) => {
      const next = [...prev];
      const updated = { ...next[idx], [field]: value };
      if (field === 'name') {
        const matched = players.find(
          (p) => (p.name || '').trim().toLowerCase() === value.trim().toLowerCase()
        );
        if (matched && !updated.roll_no) {
          updated.roll_no = matched.roll_no || '';
        }
      }
      next[idx] = updated;
      return next;
    });
  };

  const handleSaveWinners = async (clearAll = false) => {
    const payload = clearAll
      ? []
      : winnerRows
          .filter((r) => String(r.name || '').trim() !== '')
          .map((r, idx) => ({
            rank: String(r.rank || idx + 1).trim(),
            name: String(r.name || '').trim(),
            roll_no: String(r.roll_no || '').trim(),
            score: String(r.score || '').trim(),
          }));

    if (!clearAll && payload.length === 0) {
      showMessage('error', 'Enter at least one winner name before publishing.');
      return;
    }

    setSavingWinners(true);
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/standings`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      });
      await parseAdminResponse(res, 'Failed to update tournament winners.');
      globalCache.events = null;
      setPublishedWinners(payload);
      if (clearAll) {
        setWinnerRows([
          { rank: '1', name: '', roll_no: '', score: '' },
          { rank: '2', name: '', roll_no: '', score: '' },
          { rank: '3', name: '', roll_no: '', score: '' },
        ]);
        showMessage('success', 'Published winners cleared. The winners page is now hidden.');
      } else {
        showMessage('success', 'Final winners published! The Winners page is now live on Events.');
      }
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setSavingWinners(false);
    }
  };

  const handleAdminAddPlayer = async (e) => {
    e.preventDefault();
    if (!addPlayerForm.name.trim()) {
      showMessage('error', 'Player name is required.');
      return;
    }
    setBusyAction('add-player');
    try {
      const res = await fetch(`${API_BASE_URL}/api/admin/events/${cleanEventId}/pairings/players`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(addPlayerForm),
      });
      const data = await parseAdminResponse(res, 'Failed to add player.');
      setAddPlayerForm({ name: '', email: '', roll_no: '', chess_username: '' });
      setShowAddPlayerForm(false);
      showMessage('success', data.message || 'Player added.');
      if (data.player && eventInfo?.is_rated === false) {
        setPlayers((prev) => [...prev, data.player]);
        setRegCount((c) => (typeof c === 'number' ? c + 1 : c));
      } else {
        await fetchPairingsData(true);
      }
    } catch (err) {
      showMessage('error', err.message);
    } finally {
      setBusyAction('');
    }
  };

  const handleExportCsv = () => {
    const slug = (eventInfo?.title || `event-${cleanEventId}`)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || `event-${cleanEventId}`;

    if (eventInfo?.is_rated === false) {
      downloadCsv(
        `${slug}-registered-players.csv`,
        ['#', 'Player Name', 'Roll No', 'Chess.com'],
        filteredPlayers.map((p, idx) => [
          idx + 1,
          p.name || '',
          p.roll_no || '',
          p.chess_username || '',
        ])
      );
      return;
    }

    if (activeView === 'pairings' && activeRoundObj) {
      downloadCsv(
        `${slug}-round-${activeRoundObj.round_number}-pairings.csv`,
        [
          'Round',
          'Board',
          'White Seed',
          'White Name',
          'White Roll No',
          'White Rating',
          'White Score',
          'Result',
          'Black Seed',
          'Black Name',
          'Black Roll No',
          'Black Rating',
          'Black Score',
        ],
        filteredBoards.map((b) => [
          activeRoundObj.round_number,
          b.board_number,
          b.white?.seed_no ?? '',
          b.white?.name || '',
          b.white?.roll_no || '',
          b.white?.rating > 0 ? b.white.rating : 'Unr',
          b.white?.score_before ?? 0,
          b.result || '*',
          b.is_bye ? '' : (b.black?.seed_no ?? ''),
          b.is_bye ? 'BYE' : (b.black?.name || ''),
          b.is_bye ? '' : (b.black?.roll_no || ''),
          b.is_bye ? '' : (b.black?.rating > 0 ? b.black.rating : 'Unr'),
          b.is_bye ? '' : (b.black?.score_before ?? 0),
        ])
      );
      return;
    }

    if (activeView === 'standings') {
      downloadCsv(
        `${slug}-standings.csv`,
        ['Rank', 'Seed #', 'Title', 'Player Name', 'Roll No', 'Rating', 'Points', 'BH-C1', 'BH', 'SB', 'Wins', 'Black Wins'],
        filteredStandings.map((row) => [
          row.rank,
          row.seed_no,
          row.title || '',
          row.name || '',
          row.roll_no || '',
          row.rating > 0 ? row.rating : 'Unr',
          row.points,
          row.bh_cut1,
          row.bh,
          row.sb,
          row.wins,
          row.black_wins,
        ])
      );
      return;
    }

    downloadCsv(
      `${slug}-players.csv`,
      ['Seed #', 'Title', 'Player Name', 'Roll No', 'Chess.com', 'Rating', 'Points', 'Status'],
      filteredPlayers.map((p) => [
        p.seed_no,
        p.title || '',
        p.name || '',
        p.roll_no || '',
        p.chess_username || '',
        p.rating > 0 ? p.rating : 'Unr',
        p.points ?? 0,
        p.is_active ? 'Active' : 'Withdrawn',
      ])
    );
  };

  if (loading) {
    return (
      <div className="min-h-[70vh] flex flex-col items-center justify-center">
        <div className="w-12 h-12 rounded-full border-4 border-primary/20 border-t-primary animate-spin"></div>
      </div>
    );
  }

  if (error || !eventInfo) {
    return (
      <div className="min-h-[70vh] max-w-3xl mx-auto px-6 py-20 text-center">
        <h1 className="text-3xl font-serif text-on-surface mb-4">Pairings Unavailable</h1>
        <p className="text-on-surface-variant mb-8">{error || 'Tournament not found.'}</p>
        <Link
          to="/events"
          className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-primary text-[#3c2f00] font-bold text-xs uppercase tracking-widest"
        >
          <span className="material-symbols-outlined text-sm">arrow_back</span>
          Back to Events
        </Link>
      </div>
    );
  }

  const isUnrated = eventInfo.is_rated === false;

  if (isUnrated) {
    return (
      <div className="min-h-screen text-on-surface pt-4 sm:pt-6 font-sans relative">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-20 relative">
          <Link
            to="/events"
            className="group inline-flex items-center gap-2 text-on-surface-variant hover:text-primary transition-colors text-[10px] font-label uppercase tracking-widest mb-6 w-fit"
          >
            <span className="material-symbols-outlined text-sm group-hover:-translate-x-1 transition-transform">arrow_back</span>
            Back to Club Events
          </Link>

          {/* Unrated Header */}
          <div className="flex flex-col lg:flex-row lg:items-end justify-between border-b border-outline-variant/10 pb-8 mb-8 gap-6">
            <div>
              <div className="flex flex-wrap items-center gap-3 text-[11px] font-label uppercase tracking-widest mb-3">
                <span className="px-2.5 py-1 rounded-md bg-surface-container-high text-on-surface-variant border border-outline-variant/25 font-bold">
                  Unrated
                </span>
                <span className="text-on-surface-variant">
                  {formatDateRange(eventInfo.event_date, eventInfo.event_end_date)}
                </span>
                {eventInfo.location && (
                  <>
                    <span className="text-on-surface-variant/40">•</span>
                    <span className="text-on-surface-variant">{eventInfo.location}</span>
                  </>
                )}
              </div>
              <h1 className="text-4xl font-serif leading-tight text-on-surface sm:text-5xl">
                {eventInfo.title}
              </h1>
              <p className="mt-3 text-sm font-light leading-relaxed text-on-surface-variant/80 max-w-2xl">
                The list of registered players is displayed below. Please contact us in case of any discrepancies.
              </p>
            </div>

            {publishedWinners.length > 0 && (
              <Link
                to={`/events/results/${eventInfo.id}`}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-[#3c2f00] font-bold text-xs font-label uppercase tracking-widest hover:bg-[#d4af37] transition-colors shadow-md shadow-primary/10 shrink-0"
              >
                <span className="material-symbols-outlined text-base">emoji_events</span>
                View Final Winners
              </Link>
            )}
          </div>

          {/* Feedback Banner */}
          {banner && (
            <div
              className={`mb-6 p-4 rounded-xl border text-xs font-medium flex items-center justify-between gap-4 ${
                banner.type === 'success'
                  ? 'bg-emerald-950/30 border-emerald-500/30 text-emerald-300'
                  : 'bg-red-950/30 border-red-500/30 text-red-300'
              }`}
            >
              <span>{banner.text}</span>
              <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
                <span className="material-symbols-outlined text-sm">close</span>
              </button>
            </div>
          )}

          {/* Registered Players List */}
          <div className="space-y-4 mb-10">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="relative flex-1 max-w-md">
                <span className="material-symbols-outlined absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-500 text-lg">
                  search
                </span>
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search registered players by name, roll no, or Chess.com..."
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-surface-container-low border border-outline-variant/20 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                />
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-xs font-mono text-on-surface-variant">
                  {players.length} Registered
                </span>
                <button
                  type="button"
                  onClick={handleExportCsv}
                  disabled={filteredPlayers.length === 0}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-surface-container-high border border-outline-variant/25 text-on-surface text-xs font-bold uppercase tracking-wider hover:border-primary/40 hover:text-primary transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <span className="material-symbols-outlined text-sm">download</span>
                  Export CSV
                </button>
                {isAdmin && (
                  <>
                    <button
                      type="button"
                      onClick={() => setShowAddPlayerForm((v) => !v)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-primary text-[#3c2f00] text-xs font-bold uppercase tracking-wider hover:bg-[#d4af37] transition-colors"
                    >
                      <span className="material-symbols-outlined text-sm">{showAddPlayerForm ? 'close' : 'person_add'}</span>
                      {showAddPlayerForm ? 'Close' : 'Add Player'}
                    </button>
                    <button
                      type="button"
                      onClick={handleSyncPlayers}
                      disabled={busyAction !== ''}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-surface-container-high border border-primary/35 text-primary text-xs font-bold uppercase tracking-wider hover:bg-primary/10 transition-colors disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-sm">sync</span>
                      {busyAction === 'sync' ? 'Syncing...' : 'Sync Registrations'}
                    </button>
                  </>
                )}
              </div>
            </div>

            {isAdmin && showAddPlayerForm && (
              <form
                onSubmit={handleAdminAddPlayer}
                className="bg-surface-container-low border border-primary/25 rounded-2xl p-5 grid grid-cols-1 sm:grid-cols-12 gap-3 items-end"
              >
                <div className="sm:col-span-3">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">Player Name *</label>
                  <input
                    type="text"
                    required
                    value={addPlayerForm.name}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, name: e.target.value })}
                    placeholder="Full Name"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-3">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">IITK Email (Optional)</label>
                  <input
                    type="email"
                    value={addPlayerForm.email}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, email: e.target.value })}
                    placeholder="user@iitk.ac.in"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">Roll No (Optional)</label>
                  <input
                    type="text"
                    value={addPlayerForm.roll_no}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, roll_no: e.target.value })}
                    placeholder="240123"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface font-mono focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">Chess.com (Optional)</label>
                  <input
                    type="text"
                    value={addPlayerForm.chess_username}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, chess_username: e.target.value })}
                    placeholder="username"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-2">
                  <button
                    type="submit"
                    disabled={busyAction === 'add-player'}
                    className="w-full px-4 py-2 rounded-lg bg-primary text-[#3c2f00] text-xs font-bold uppercase tracking-wider hover:bg-[#d4af37] transition-colors disabled:opacity-50"
                  >
                    {busyAction === 'add-player' ? 'Adding...' : 'Add Player'}
                  </button>
                </div>
              </form>
            )}

            <div className="bg-surface-container-low border border-outline-variant/20 rounded-2xl overflow-hidden shadow-xl">
              {filteredPlayers.length === 0 ? (
                <div className="p-12 text-center text-sm text-on-surface-variant">
                  No players registered for this tournament yet.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse min-w-[600px]">
                    <thead>
                      <tr className="bg-[#151515] border-b border-outline-variant/15 text-[10px] font-mono uppercase tracking-widest text-on-surface-variant">
                        <th className="py-3.5 px-4 text-center w-16">#</th>
                        <th className="py-3.5 px-4">Player Name</th>
                        <th className="py-3.5 px-4">Roll No</th>
                        <th className="py-3.5 px-4">Chess.com</th>
                        {isAdmin && <th className="py-3.5 px-4 text-right">Remove</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-outline-variant/10 text-sm">
                      {filteredPlayers.map((p, idx) => (
                        <tr key={p.id} className="hover:bg-surface-container/30 transition-colors">
                          <td className="py-3.5 px-4 text-center font-mono text-xs text-zinc-400">
                            {idx + 1}
                          </td>
                          <td className="py-3.5 px-4 font-semibold text-on-surface">
                            {p.name}
                          </td>
                          <td className="py-3.5 px-4 font-mono text-xs text-zinc-400">
                            {p.roll_no || '—'}
                          </td>
                          <td className="py-3.5 px-4 text-xs text-primary/90">
                            {p.chess_username || '—'}
                          </td>
                          {isAdmin && (
                            <td className="py-3.5 px-4 text-right">
                              <button
                                type="button"
                                onClick={() => handleDeletePlayer(p)}
                                disabled={busyAction === `del-player-${p.id}`}
                                className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-red-950/30 border border-red-500/30 text-red-300 hover:bg-red-900/40 text-xs font-semibold transition-colors disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-sm">delete</span>
                                Remove
                              </button>
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* Admin: Update Final Winners & Total Points */}
          {isAdmin && (
            <div id="winners" className="bg-surface-container-low border border-primary/25 rounded-2xl p-6 shadow-lg space-y-5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-outline-variant/10 pb-4">
                <div>
                  <div className="flex items-center gap-2 text-primary text-xs font-label uppercase tracking-widest font-bold">
                    <span className="material-symbols-outlined text-base">emoji_events</span>
                    Update Final Winners
                  </div>
                  <p className="text-xs text-on-surface-variant mt-1">
                    Enter the top players and their total points once the tournament ends. The public Winners page will only appear after you publish.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      setWinnerRows((prev) => [
                        ...prev,
                        { rank: String(prev.length + 1), name: '', roll_no: '', score: '' },
                      ])
                    }
                    className="px-3.5 py-2 rounded-xl bg-surface-container border border-outline-variant/25 text-xs font-bold uppercase tracking-wider text-on-surface hover:border-primary/40 transition-colors"
                  >
                    + Add Row
                  </button>
                  {publishedWinners.length > 0 && (
                    <button
                      type="button"
                      onClick={() => handleSaveWinners(true)}
                      disabled={savingWinners}
                      className="px-3.5 py-2 rounded-xl bg-red-950/30 border border-red-500/30 text-red-300 text-xs font-bold uppercase tracking-wider hover:bg-red-900/40 transition-colors disabled:opacity-50"
                    >
                      Clear Winners
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => handleSaveWinners(false)}
                    disabled={savingWinners}
                    className="px-5 py-2 rounded-xl bg-primary text-[#3c2f00] text-xs font-bold uppercase tracking-wider hover:bg-[#d4af37] transition-colors disabled:opacity-50"
                  >
                    {savingWinners ? 'Saving...' : 'Publish Winners'}
                  </button>
                </div>
              </div>

              <datalist id="unrated-registered-players">
                {players.map((p) => (
                  <option key={p.id} value={p.name} />
                ))}
              </datalist>

              <div className="space-y-2.5">
                {winnerRows.map((row, idx) => (
                  <div
                    key={idx}
                    className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-center bg-surface-container/30 border border-outline-variant/15 p-3 rounded-xl"
                  >
                    <div className="sm:col-span-2">
                      <label className="block text-[10px] font-mono uppercase text-zinc-500 mb-1">Rank</label>
                      <input
                        type="text"
                        value={row.rank}
                        onChange={(e) => handleWinnerFieldChange(idx, 'rank', e.target.value)}
                        placeholder="1"
                        className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-primary font-mono font-bold focus:outline-none focus:border-primary/50"
                      />
                    </div>
                    <div className="sm:col-span-5">
                      <label className="block text-[10px] font-mono uppercase text-zinc-500 mb-1">Player Name</label>
                      <input
                        type="text"
                        list="unrated-registered-players"
                        value={row.name}
                        onChange={(e) => handleWinnerFieldChange(idx, 'name', e.target.value)}
                        placeholder="Select or type player name"
                        className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-[10px] font-mono uppercase text-zinc-500 mb-1">Roll No (Opt.)</label>
                      <input
                        type="text"
                        value={row.roll_no}
                        onChange={(e) => handleWinnerFieldChange(idx, 'roll_no', e.target.value)}
                        placeholder="e.g. 240123"
                        className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface font-mono focus:outline-none focus:border-primary/50"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-[10px] font-mono uppercase text-zinc-500 mb-1">Total Points</label>
                      <input
                        type="text"
                        value={row.score}
                        onChange={(e) => handleWinnerFieldChange(idx, 'score', e.target.value)}
                        placeholder="e.g. 6.5"
                        className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface font-mono focus:outline-none focus:border-primary/50"
                      />
                    </div>
                    <div className="sm:col-span-1 flex justify-end pt-4 sm:pt-0">
                      <button
                        type="button"
                        onClick={() => setWinnerRows((prev) => prev.filter((_, i) => i !== idx))}
                        className="p-2 text-zinc-500 hover:text-red-400 rounded-lg transition-colors"
                        title="Remove row"
                      >
                        <span className="material-symbols-outlined text-base">close</span>
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
        <Footer />
      </div>
    );
  }

  return (
    <div className="min-h-screen text-on-surface pt-4 sm:pt-6 font-sans relative">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-20 relative">
        <Link
          to="/events"
          className="group inline-flex items-center gap-2 text-on-surface-variant hover:text-primary transition-colors text-[10px] font-label uppercase tracking-widest mb-6 w-fit"
        >
          <span className="material-symbols-outlined text-sm group-hover:-translate-x-1 transition-transform">arrow_back</span>
          Back to Club Events
        </Link>

        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-end justify-between border-b border-outline-variant/10 pb-8 mb-8 gap-6">
          <div>
            <div className="flex flex-wrap items-center gap-3 text-[11px] font-label uppercase tracking-widest mb-3">
              <span className="px-2.5 py-1 rounded-md bg-primary/15 text-primary border border-primary/30 font-bold">
                FIDE Dutch Swiss
              </span>
              {eventInfo.is_rated === false && (
                <span className="px-2.5 py-1 rounded-md bg-surface-container-high text-on-surface-variant border border-outline-variant/25 font-bold">
                  Unrated
                </span>
              )}
              <span className="text-on-surface-variant">
                {formatDateRange(eventInfo.event_date, eventInfo.event_end_date)}
              </span>
              {eventInfo.location && (
                <>
                  <span className="text-on-surface-variant/40">•</span>
                  <span className="text-on-surface-variant">{eventInfo.location}</span>
                </>
              )}
              <span className="text-on-surface-variant/40">•</span>
              <span className="text-on-surface font-semibold">
                {rounds.length > 0 ? `Round ${latestRoundNum} of ${config.total_rounds}` : `${config.total_rounds} Rounds Scheduled`}
              </span>
            </div>
            <h1 className="text-4xl font-serif leading-tight text-on-surface sm:text-5xl">
              {eventInfo.title} Pairings
            </h1>
            <p className="mt-3 text-sm font-light leading-relaxed text-on-surface-variant/80 max-w-2xl">
              Official FIDE C.04.3 Dutch System pairings, round-by-round boards, and live Buchholz/Sonneborn-Berger standings.
            </p>
          </div>

          {/* Primary Navigation Tabs */}
          <div className="flex flex-wrap bg-surface-container border border-outline-variant/15 p-1 rounded-xl gap-1 shrink-0">
            <button
              type="button"
              onClick={() => setActiveView('pairings')}
              className={`px-4 py-2 rounded-lg text-xs font-bold uppercase tracking-wider transition-colors ${
                activeView === 'pairings' ? 'bg-primary text-[#3c2f00]' : 'text-on-surface-variant hover:text-on-surface'
              }`}
            >
              Pairings
            </button>
            <button
              type="button"
              onClick={() => setActiveView('standings')}
              className={`px-4 py-2 rounded-lg text-xs font-bold uppercase tracking-wider transition-colors ${
                activeView === 'standings' ? 'bg-primary text-[#3c2f00]' : 'text-on-surface-variant hover:text-on-surface'
              }`}
            >
              Live Standings
            </button>
            <button
              type="button"
              onClick={() => setActiveView('players')}
              className={`px-4 py-2 rounded-lg text-xs font-bold uppercase tracking-wider transition-colors ${
                activeView === 'players' ? 'bg-primary text-[#3c2f00]' : 'text-on-surface-variant hover:text-on-surface'
              }`}
            >
              Players ({players.length})
            </button>
          </div>
        </div>

        {/* Feedback Banner */}
        {banner && (
          <div
            className={`mb-6 p-4 rounded-xl border text-xs font-medium flex items-center justify-between gap-4 ${
              banner.type === 'success'
                ? 'bg-emerald-950/30 border-emerald-500/30 text-emerald-300'
                : 'bg-red-950/30 border-red-500/30 text-red-300'
            }`}
          >
            <span>{banner.text}</span>
            <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
              <span className="material-symbols-outlined text-sm">close</span>
            </button>
          </div>
        )}

        {/* ADMIN PAIRING CONSOLE (STRICTLY ADMIN-ONLY) */}
        {isAdmin && (
          <div className="mb-8 bg-surface-container-low border border-primary/25 rounded-2xl p-6 shadow-lg space-y-5">
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 border-b border-outline-variant/10 pb-4">
              <div>
                <div className="flex items-center gap-2 text-primary text-xs font-label uppercase tracking-widest font-bold">
                  <span className="material-symbols-outlined text-base">admin_panel_settings</span>
                  Arbiter &amp; Admin Pairing Console
                </div>
                <p className="text-xs text-on-surface-variant mt-1">
                  Only club admins can sync registrations, adjust player ratings/seeds, generate FIDE rounds, and update results.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={handleSyncPlayers}
                  disabled={busyAction !== ''}
                  title="New registrations sync automatically. Use this to refresh edited player profiles or pull late registrants after Round 1."
                  className="px-4 py-2 rounded-xl bg-surface-container border border-outline-variant/30 text-on-surface hover:border-primary/50 hover:text-primary text-xs font-bold uppercase tracking-wider transition-colors flex items-center gap-2 disabled:opacity-50"
                >
                  <span className="material-symbols-outlined text-sm">sync</span>
                  {busyAction === 'sync'
                    ? 'Syncing...'
                    : `Sync Registrations${regCount !== null ? ` (${regCount})` : ''}`}
                </button>

                {latestRoundNum < config.total_rounds && (
                  <button
                    type="button"
                    onClick={handleGenerateRound}
                    disabled={busyAction !== ''}
                    className="px-5 py-2 rounded-xl bg-primary text-[#3c2f00] hover:bg-[#d4af37] text-xs font-bold uppercase tracking-widest transition-colors flex items-center gap-2 shadow-md shadow-primary/15 disabled:opacity-50"
                  >
                    <span className="material-symbols-outlined text-sm">auto_awesome</span>
                    {busyAction === 'generate'
                      ? 'Pairing...'
                      : `Generate Round ${latestRoundNum + 1}`}
                  </button>
                )}

                {latestRoundNum > 0 && (
                  <button
                    type="button"
                    onClick={handleDeleteLatestRound}
                    disabled={busyAction !== ''}
                    className="px-3.5 py-2 rounded-xl bg-red-950/30 border border-red-900/40 text-red-400 hover:bg-red-900/40 text-xs font-bold uppercase tracking-wider transition-colors disabled:opacity-50"
                  >
                    Delete Round {latestRoundNum}
                  </button>
                )}

                {latestRoundNum > 0 && (
                  eventInfo.is_rated === false ? (
                    <span className="px-3.5 py-2 rounded-xl bg-surface-container-high border border-outline-variant/20 text-on-surface-variant text-xs font-bold uppercase tracking-wider">
                      Unrated Tournament (Ratings Disabled)
                    </span>
                  ) : config.ratings_applied ? (
                    <span className="px-3.5 py-2 rounded-xl bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-xs font-bold uppercase tracking-wider">
                      IITK Ratings Applied ✓
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={handleApplyGlicko2Ratings}
                      disabled={busyAction !== ''}
                      className="px-4 py-2 rounded-xl bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/25 text-xs font-bold uppercase tracking-wider transition-colors disabled:opacity-50"
                    >
                      {busyAction === 'apply-ratings' ? 'Applying Ratings...' : 'Apply IITK Ratings'}
                    </button>
                  )
                )}
              </div>
            </div>

            {/* Config Row */}
            <form onSubmit={handleSaveConfig} className="flex flex-wrap items-end gap-4 text-xs">
              <div>
                <label className="block text-[10px] font-mono uppercase tracking-wider text-on-surface-variant mb-1">
                  Total Rounds
                </label>
                <input
                  type="number"
                  min={Math.max(1, latestRoundNum)}
                  max={20}
                  value={configForm.total_rounds}
                  onChange={(e) => setConfigForm({ ...configForm, total_rounds: e.target.value })}
                  className="w-28 px-3 py-2 bg-[#111111] border border-gray-800 rounded-lg text-on-surface focus:border-primary focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-[10px] font-mono uppercase tracking-wider text-on-surface-variant mb-1">
                  R1 Board 1 Color
                </label>
                <select
                  value={configForm.initial_color}
                  onChange={(e) => setConfigForm({ ...configForm, initial_color: e.target.value })}
                  className="px-3 py-2 bg-[#111111] border border-gray-800 rounded-lg text-on-surface focus:border-primary focus:outline-none"
                >
                  <option value="W">Seed 1 = White</option>
                  <option value="B">Seed 1 = Black</option>
                </select>
              </div>

              <button
                type="submit"
                disabled={busyAction !== ''}
                className="px-4 py-2 rounded-lg bg-surface-container-high border border-outline-variant/25 hover:border-primary/40 text-on-surface font-bold uppercase tracking-wider transition-colors"
              >
                {busyAction === 'config' ? 'Saving...' : 'Save Settings'}
              </button>
            </form>
          </div>
        )}

        {/* ROUND SELECTOR & SEARCH BAR */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6">
          {activeView === 'pairings' ? (
            <div className="flex flex-wrap items-center gap-2">
              {rounds.length === 0 ? (
                <span className="text-xs font-mono uppercase tracking-wider text-on-surface-variant">
                  No rounds paired yet
                </span>
              ) : (
                rounds.map((r) => {
                  const isCurrent = r.round_number === latestRoundNum;
                  const isSelected = r.round_number === selectedRoundNum;
                  return (
                    <button
                      key={r.round_number}
                      type="button"
                      onClick={() => setSelectedRoundNum(r.round_number)}
                      className={`px-4 py-2 rounded-xl text-xs font-bold uppercase tracking-wider border transition-all flex items-center gap-2 ${
                        isSelected
                          ? 'bg-primary text-[#3c2f00] border-primary shadow-md shadow-primary/15'
                          : 'bg-surface-container-low text-on-surface-variant border-outline-variant/20 hover:border-primary/40 hover:text-on-surface'
                      }`}
                    >
                      <span>Round {r.round_number}</span>
                      {isCurrent && (
                        <span
                          className={`px-1.5 py-0.5 rounded text-[9px] font-mono ${
                            isSelected ? 'bg-[#3c2f00]/20 text-[#3c2f00]' : 'bg-primary/15 text-primary'
                          }`}
                        >
                          CURRENT
                        </span>
                      )}
                    </button>
                  );
                })
              )}
            </div>
          ) : (
            <div className="text-sm font-serif text-on-surface-variant">
              {activeView === 'standings'
                ? 'Official FIDE Standings (Points • Buchholz Cut 1 • Buchholz • Sonneborn-Berger)'
                : `Tournament Start List (${players.length} Players)`}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3 w-full md:w-auto">
            <div className="relative flex-1 md:w-72">
              <span className="material-symbols-outlined text-base text-on-surface-variant absolute left-3 top-1/2 -translate-y-1/2">
                search
              </span>
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search player, roll no, board..."
                className="w-full pl-9 pr-3 py-2 bg-surface-container-low border border-outline-variant/20 rounded-xl text-xs text-on-surface placeholder:text-on-surface-variant/50 focus:outline-none focus:border-primary"
              />
            </div>
            <button
              type="button"
              onClick={handleExportCsv}
              disabled={
                (activeView === 'pairings' && filteredBoards.length === 0) ||
                (activeView === 'standings' && filteredStandings.length === 0) ||
                (activeView === 'players' && filteredPlayers.length === 0)
              }
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-surface-container-high border border-outline-variant/25 text-on-surface text-xs font-bold uppercase tracking-wider hover:border-primary/40 hover:text-primary transition-colors disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
            >
              <span className="material-symbols-outlined text-sm">download</span>
              Export CSV
            </button>
          </div>
        </div>

        {/* --- VIEW 1: PAIRINGS TABLE --- */}
        {activeView === 'pairings' && (
          <>
            {!activeRoundObj ? (
              <div className="bg-surface-container-low border border-outline-variant/15 rounded-3xl p-12 text-center">
                <div className="w-16 h-16 rounded-full bg-primary/10 border border-primary/20 flex items-center justify-center text-primary mx-auto mb-5">
                  <span className="material-symbols-outlined text-3xl">table_chart</span>
                </div>
                <h2 className="text-2xl font-serif font-bold text-on-surface mb-2">
                  Round 1 Pairings Pending
                </h2>
                <p className="text-sm text-on-surface-variant/75 max-w-md mx-auto">
                  {isAdmin
                    ? 'Sync registered players and click "Generate Round 1" in the Arbiter Console above to publish official FIDE Dutch System pairings.'
                    : 'Pairings for the opening round will appear here once the tournament arbiters finalize registration check-in.'}
                </p>
              </div>
            ) : (
              <div
                key={activeRoundObj.round_number}
                className="bg-surface-container-low border border-outline-variant/20 rounded-2xl overflow-hidden shadow-xl transition-all duration-200"
              >
                <div className="px-6 py-4 bg-surface-container/60 border-b border-outline-variant/15 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <h2 className="text-xl font-serif font-bold text-on-surface">
                      Round {activeRoundObj.round_number} Pairings
                    </h2>
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-[10px] font-mono uppercase font-bold border ${
                        activeRoundObj.status === 'completed'
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                          : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                      }`}
                    >
                      {activeRoundObj.status === 'completed' ? 'Completed' : 'In Progress'}
                    </span>
                  </div>
                  <span className="text-xs font-mono text-on-surface-variant">
                    {filteredBoards.length} Board{filteredBoards.length === 1 ? '' : 's'}
                  </span>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse min-w-[720px]">
                    <thead>
                      <tr className="bg-[#151515] border-b border-outline-variant/15 text-[10px] font-mono uppercase tracking-widest text-on-surface-variant">
                        <th className="py-3.5 px-4 text-center w-16">Bo.</th>
                        <th className="py-3.5 px-4">White</th>
                        <th className="py-3.5 px-3 text-center w-20">Pts</th>
                        <th className="py-3.5 px-4 text-center w-32">Result</th>
                        <th className="py-3.5 px-3 text-center w-20">Pts</th>
                        <th className="py-3.5 px-4">Black</th>
                        {isAdmin && <th className="py-3.5 px-4 text-right">Arbiter Controls</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-outline-variant/10 text-sm">
                      {filteredBoards.map((board) => {
                        const badge = formatResultBadge(board.result);
                        return (
                          <tr key={board.id} className="hover:bg-surface-container/30 transition-colors">
                            <td className="py-4 px-4 text-center font-mono font-bold text-primary">
                              {board.board_number}
                            </td>

                            {/* White Player */}
                            <td className="py-4 px-4">
                              <div className="flex items-center gap-2.5">
                                <span
                                  title="White pieces"
                                  className="w-3.5 h-3.5 rounded-sm bg-zinc-100 border border-zinc-400 shrink-0 shadow-sm"
                                />
                                <div>
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="text-[11px] font-mono text-zinc-500">
                                      #{board.white?.seed_no}
                                    </span>
                                    {board.white?.title && (
                                      <span className="px-1.5 py-0.5 rounded bg-primary/15 text-primary font-mono text-[10px] font-bold">
                                        {board.white.title}
                                      </span>
                                    )}
                                    <span className="font-semibold text-on-surface">
                                      {board.white?.name || 'Unknown'}
                                    </span>
                                    {board.white?.rating > 0 && (
                                      <span className="text-[11px] font-mono text-zinc-400">
                                        ({board.white.rating})
                                      </span>
                                    )}
                                  </div>
                                  {board.white?.roll_no && (
                                    <div className="text-[11px] font-mono text-zinc-500">
                                      {board.white.roll_no}
                                    </div>
                                  )}
                                </div>
                              </div>
                            </td>

                            <td className="py-4 px-3 text-center font-mono text-xs text-zinc-300">
                              {board.white?.score_before ?? 0}
                            </td>

                            {/* Result */}
                            <td className="py-4 px-4 text-center">
                              <span
                                className={`inline-block px-3 py-1 rounded-lg border font-mono text-xs font-bold tracking-wider ${badge.cls}`}
                              >
                                {badge.text}
                              </span>
                            </td>

                            <td className="py-4 px-3 text-center font-mono text-xs text-zinc-300">
                              {board.is_bye ? '—' : (board.black?.score_before ?? 0)}
                            </td>

                            {/* Black Player */}
                            <td className="py-4 px-4">
                              {board.is_bye ? (
                                <div className="text-xs font-mono uppercase tracking-wider text-primary/90 italic">
                                  {board.result === 'HALF_BYE'
                                    ? 'Requested Half-Point Bye'
                                    : board.result === 'ZERO_BYE'
                                      ? 'Zero-Point Bye'
                                      : 'Pairing-Allocated Bye (1.0 pt)'}
                                </div>
                              ) : (
                                <div className="flex items-center gap-2.5">
                                  <span
                                    title="Black pieces"
                                    className="w-3.5 h-3.5 rounded-sm bg-zinc-900 border border-zinc-500 shrink-0"
                                  />
                                  <div>
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="text-[11px] font-mono text-zinc-500">
                                        #{board.black?.seed_no}
                                      </span>
                                      {board.black?.title && (
                                        <span className="px-1.5 py-0.5 rounded bg-primary/15 text-primary font-mono text-[10px] font-bold">
                                          {board.black.title}
                                        </span>
                                      )}
                                      <span className="font-semibold text-on-surface">
                                        {board.black?.name || 'Unknown'}
                                      </span>
                                      {board.black?.rating > 0 && (
                                        <span className="text-[11px] font-mono text-zinc-400">
                                          ({board.black.rating})
                                        </span>
                                      )}
                                    </div>
                                    {board.black?.roll_no && (
                                      <div className="text-[11px] font-mono text-zinc-500">
                                        {board.black.roll_no}
                                      </div>
                                    )}
                                  </div>
                                </div>
                              )}
                            </td>

                            {/* Admin Inline Result & Swap Controls */}
                            {isAdmin && (
                              <td className="py-4 px-4 text-right">
                                <div className="inline-flex items-center justify-end gap-1.5">
                                  <select
                                    value={board.result}
                                    disabled={busyAction === `board-${board.id}`}
                                    onChange={(e) =>
                                      handleUpdateBoard(activeRoundObj.round_number, board.id, {
                                        result: e.target.value,
                                      })
                                    }
                                    className="px-2.5 py-1.5 bg-[#111111] border border-gray-700 rounded-lg text-xs font-mono text-on-surface focus:border-primary focus:outline-none"
                                  >
                                    {(board.is_bye ? BYE_OPTIONS : RESULT_OPTIONS).map((opt) => (
                                      <option key={opt.value} value={opt.value}>
                                        {opt.label}
                                      </option>
                                    ))}
                                  </select>

                                  {!board.is_bye && (
                                    <button
                                      type="button"
                                      title="Swap White & Black"
                                      disabled={busyAction === `board-${board.id}`}
                                      onClick={() =>
                                        handleUpdateBoard(activeRoundObj.round_number, board.id, {
                                          swap_colors: true,
                                        })
                                      }
                                      className="p-1.5 rounded-lg bg-surface-container border border-outline-variant/20 hover:border-primary/50 text-on-surface-variant hover:text-primary transition-colors"
                                    >
                                      <span className="material-symbols-outlined text-sm">swap_horiz</span>
                                    </button>
                                  )}
                                </div>
                              </td>
                            )}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </>
        )}

        {/* --- VIEW 2: STANDINGS TABLE --- */}
        {activeView === 'standings' && (
          <div className="bg-surface-container-low border border-outline-variant/20 rounded-2xl overflow-hidden shadow-xl">
            {filteredStandings.length === 0 ? (
              <div className="p-12 text-center text-sm text-on-surface-variant">
                No standings recorded yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse min-w-[760px]">
                  <thead>
                    <tr className="bg-[#151515] border-b border-outline-variant/15 text-[10px] font-mono uppercase tracking-widest text-on-surface-variant">
                      <th className="py-3.5 px-4 text-center w-16">Rank</th>
                      <th className="py-3.5 px-3 text-center w-16">SNo</th>
                      <th className="py-3.5 px-4">Player</th>
                      <th className="py-3.5 px-4">Roll No</th>
                      <th className="py-3.5 px-3 text-center">Rtg</th>
                      <th className="py-3.5 px-4 text-center">Pts</th>
                      <th className="py-3.5 px-3 text-center" title="Buchholz Cut 1">BH-C1</th>
                      <th className="py-3.5 px-3 text-center" title="Buchholz">BH</th>
                      <th className="py-3.5 px-3 text-center" title="Sonneborn-Berger">SB</th>
                      <th className="py-3.5 px-3 text-center" title="Number of Wins">Wins</th>
                      <th className="py-3.5 px-3 text-center" title="Wins with Black">B.Win</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline-variant/10 text-sm">
                    {filteredStandings.map((row) => (
                      <tr key={row.player_id} className="hover:bg-surface-container/30 transition-colors">
                        <td className="py-3.5 px-4 text-center font-mono font-bold text-primary">
                          {row.rank}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-500">
                          {row.seed_no}
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="flex items-center gap-2">
                            {row.title && (
                              <span className="px-1.5 py-0.5 rounded bg-primary/15 text-primary font-mono text-[10px] font-bold">
                                {row.title}
                              </span>
                            )}
                            <span className="font-semibold text-on-surface">{row.name}</span>
                            {!row.is_active && (
                              <span className="px-1.5 py-0.5 rounded bg-red-500/15 text-red-400 text-[9px] font-mono uppercase">
                                Withdrawn
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 px-4 font-mono text-xs text-zinc-400">
                          {row.roll_no || '—'}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-300">
                          {row.rating > 0 ? row.rating : 'Unr'}
                        </td>
                        <td className="py-3.5 px-4 text-center font-mono font-bold text-primary">
                          {row.points}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-300">
                          {row.bh_cut1}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-400">
                          {row.bh}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-300">
                          {row.sb}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-400">
                          {row.wins}
                        </td>
                        <td className="py-3.5 px-3 text-center font-mono text-xs text-zinc-400">
                          {row.black_wins}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* --- VIEW 3: PLAYERS ROSTER --- */}
        {activeView === 'players' && (
          <div className="space-y-4">
            {isAdmin && (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    onClick={() => setShowAddPlayerForm((v) => !v)}
                    className="px-4 py-2 rounded-xl bg-primary text-[#3c2f00] text-xs font-bold uppercase tracking-wider hover:bg-[#d4af37] transition-colors"
                  >
                    {showAddPlayerForm ? 'Close Form' : '+ Add Player'}
                  </button>
                  {rounds.length === 0 && players.length > 0 && (
                    <button
                      type="button"
                      onClick={handleReseedPlayers}
                      disabled={busyAction !== ''}
                      className="px-4 py-2 rounded-xl bg-surface-container border border-outline-variant/25 text-xs font-bold uppercase tracking-wider hover:border-primary/40 text-on-surface transition-colors"
                    >
                      {busyAction === 'reseed' ? 'Re-seeding...' : 'Re-seed FIDE Order'}
                    </button>
                  )}
                </div>
                <span className="text-xs text-on-surface-variant">
                  FIDE seeding order: Rating (desc) → Title → Name (A–Z)
                </span>
              </div>
            )}

            {isAdmin && showAddPlayerForm && (
              <form
                onSubmit={handleAdminAddPlayer}
                className="bg-surface-container-low border border-primary/25 rounded-2xl p-5 grid grid-cols-1 sm:grid-cols-12 gap-3 items-end"
              >
                <div className="sm:col-span-3">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">Player Name *</label>
                  <input
                    type="text"
                    required
                    value={addPlayerForm.name}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, name: e.target.value })}
                    placeholder="Full Name"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-3">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">IITK Email (Optional)</label>
                  <input
                    type="email"
                    value={addPlayerForm.email}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, email: e.target.value })}
                    placeholder="user@iitk.ac.in"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">Roll No (Optional)</label>
                  <input
                    type="text"
                    value={addPlayerForm.roll_no}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, roll_no: e.target.value })}
                    placeholder="240123"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface font-mono focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-mono uppercase text-zinc-400 mb-1">Chess.com (Optional)</label>
                  <input
                    type="text"
                    value={addPlayerForm.chess_username}
                    onChange={(e) => setAddPlayerForm({ ...addPlayerForm, chess_username: e.target.value })}
                    placeholder="username"
                    className="w-full px-3 py-2 rounded-lg bg-[#111111] border border-gray-800 text-sm text-on-surface focus:outline-none focus:border-primary/50"
                  />
                </div>
                <div className="sm:col-span-2">
                  <button
                    type="submit"
                    disabled={busyAction === 'add-player'}
                    className="w-full px-4 py-2 rounded-lg bg-primary text-[#3c2f00] text-xs font-bold uppercase tracking-wider hover:bg-[#d4af37] transition-colors disabled:opacity-50"
                  >
                    {busyAction === 'add-player' ? 'Adding...' : 'Add Player'}
                  </button>
                </div>
              </form>
            )}

            <div className="bg-surface-container-low border border-outline-variant/20 rounded-2xl overflow-hidden shadow-xl">
              {filteredPlayers.length === 0 ? (
                <div className="p-12 text-center text-sm text-on-surface-variant">
                  No players synced to this tournament yet.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse min-w-[700px]">
                    <thead>
                      <tr className="bg-[#151515] border-b border-outline-variant/15 text-[10px] font-mono uppercase tracking-widest text-on-surface-variant">
                        <th className="py-3.5 px-4 text-center w-20">Seed #</th>
                        <th className="py-3.5 px-4">Player Name</th>
                        <th className="py-3.5 px-4">Roll No</th>
                        <th className="py-3.5 px-4">Chess.com</th>
                        <th className="py-3.5 px-4 text-center">Rating</th>
                        <th className="py-3.5 px-4 text-center">Pts</th>
                        <th className="py-3.5 px-4 text-center">Status</th>
                        {isAdmin && <th className="py-3.5 px-4 text-right">Actions</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-outline-variant/10 text-sm">
                      {filteredPlayers.map((p) => {
                        const isEditing = editingPlayerId === p.id;
                        return (
                          <tr key={p.id} className="hover:bg-surface-container/30 transition-colors">
                            <td className="py-3.5 px-4 text-center font-mono font-bold text-primary">
                              {p.seed_no}
                            </td>
                            <td className="py-3.5 px-4">
                              {isEditing ? (
                                <div className="flex items-center gap-2">
                                  <input
                                    value={editPlayerForm.title || ''}
                                    onChange={(e) => setEditPlayerForm({ ...editPlayerForm, title: e.target.value })}
                                    placeholder="Title"
                                    className="w-16 px-2 py-1 bg-[#111111] border border-gray-700 rounded text-xs"
                                  />
                                  <input
                                    value={editPlayerForm.name || ''}
                                    onChange={(e) => setEditPlayerForm({ ...editPlayerForm, name: e.target.value })}
                                    className="flex-1 px-2 py-1 bg-[#111111] border border-gray-700 rounded text-xs"
                                  />
                                </div>
                              ) : (
                                <div className="flex items-center gap-2">
                                  {p.title && (
                                    <span className="px-1.5 py-0.5 rounded bg-primary/15 text-primary font-mono text-[10px] font-bold">
                                      {p.title}
                                    </span>
                                  )}
                                  <span className="font-semibold text-on-surface">{p.name}</span>
                                </div>
                              )}
                            </td>
                            <td className="py-3.5 px-4 font-mono text-xs text-zinc-400">
                              {isEditing ? (
                                <input
                                  value={editPlayerForm.roll_no || ''}
                                  onChange={(e) => setEditPlayerForm({ ...editPlayerForm, roll_no: e.target.value })}
                                  className="w-28 px-2 py-1 bg-[#111111] border border-gray-700 rounded text-xs"
                                />
                              ) : (
                                p.roll_no || '—'
                              )}
                            </td>
                            <td className="py-3.5 px-4 text-xs text-primary/90">
                              {p.chess_username || '—'}
                            </td>
                            <td className="py-3.5 px-4 text-center font-mono text-xs">
                              {isEditing ? (
                                <input
                                  type="number"
                                  min={0}
                                  value={editPlayerForm.rating ?? 0}
                                  onChange={(e) => setEditPlayerForm({ ...editPlayerForm, rating: e.target.value })}
                                  className="w-20 px-2 py-1 bg-[#111111] border border-gray-700 rounded text-xs text-center"
                                />
                              ) : p.rating > 0 ? (
                                p.rating
                              ) : (
                                <span className="text-zinc-500">Unrated</span>
                              )}
                            </td>
                            <td className="py-3.5 px-4 text-center font-mono font-bold text-on-surface">
                              {p.points ?? 0}
                            </td>
                            <td className="py-3.5 px-4 text-center">
                              {isEditing ? (
                                <label className="inline-flex items-center gap-1.5 text-xs cursor-pointer">
                                  <input
                                    type="checkbox"
                                    checked={Boolean(editPlayerForm.is_active)}
                                    onChange={(e) =>
                                      setEditPlayerForm({ ...editPlayerForm, is_active: e.target.checked })
                                    }
                                  />
                                  <span>Active</span>
                                </label>
                              ) : p.is_active ? (
                                <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/25 text-[10px] font-mono uppercase">
                                  Active
                                </span>
                              ) : (
                                <span className="px-2 py-0.5 rounded bg-red-500/15 text-red-400 border border-red-500/25 text-[10px] font-mono uppercase">
                                  Withdrawn
                                </span>
                              )}
                            </td>
                            {isAdmin && (
                              <td className="py-3.5 px-4 text-right">
                                {isEditing ? (
                                  <div className="inline-flex items-center gap-2">
                                    <button
                                      type="button"
                                      onClick={() => handleSavePlayerEdit(p.id)}
                                      className="px-2.5 py-1 bg-primary text-[#3c2f00] rounded text-xs font-bold"
                                    >
                                      Save
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setEditingPlayerId(null)}
                                      className="px-2.5 py-1 bg-zinc-800 text-zinc-300 rounded text-xs"
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                ) : (
                                  <div className="inline-flex items-center gap-1">
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setEditingPlayerId(p.id);
                                        setEditPlayerForm({
                                          name: p.name,
                                          roll_no: p.roll_no,
                                          chess_username: p.chess_username,
                                          rating: p.rating,
                                          title: p.title,
                                          fide_id: p.fide_id,
                                          is_active: p.is_active,
                                        });
                                      }}
                                      className="p-1.5 text-zinc-400 hover:text-primary rounded-lg transition-colors"
                                      title="Edit Player"
                                    >
                                      <span className="material-symbols-outlined text-sm">edit</span>
                                    </button>
                                    {rounds.length === 0 && (
                                      <button
                                        type="button"
                                        onClick={() => handleDeletePlayer(p)}
                                        className="p-1.5 text-zinc-500 hover:text-red-400 rounded-lg transition-colors"
                                        title="Remove Player"
                                      >
                                        <span className="material-symbols-outlined text-sm">delete</span>
                                      </button>
                                    )}
                                  </div>
                                )}
                              </td>
                            )}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      <Footer />
    </div>
  );
};

export default Pairings;
