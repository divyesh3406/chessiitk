import { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import confetti from 'canvas-confetti';
import { OFFICIAL_EVENTS } from '../constants/events';
import { API_BASE_URL } from '../config';
import { globalCache } from '../utils/cache';

const formatRegCountdown = (deadlineIso, nowMs) => {
  if (!deadlineIso) return null;
  const targetMs = new Date(deadlineIso).getTime();
  if (Number.isNaN(targetMs)) return null;
  const diff = targetMs - nowMs;
  if (diff <= 0) return { expired: true, label: 'Registration Closed' };

  const totalSec = Math.floor(diff / 1000);
  const days = Math.floor(totalSec / 86400);
  const hours = Math.floor((totalSec % 86400) / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n) => String(n).padStart(2, '0');
  const label = days > 0
    ? `${days}d ${pad(hours)}h ${pad(mins)}m ${pad(secs)}s`
    : `${pad(hours)}h ${pad(mins)}m ${pad(secs)}s`;
  return { expired: false, label };
};

const EventRegistration = () => {
  const { id } = useParams();
  const [event, setEvent] = useState(null);
  const [loading, setLoading] = useState(true);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [formData, setFormData] = useState({ name: '', rollNo: '', phone: '', email: '', chesscom: '', remarks: '' });
  const [isSubmitted, setIsSubmitted] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    let found = OFFICIAL_EVENTS.find(e => String(e.id) === String(id));
    if (found) {
      setEvent(found);
      setLoading(false);
      return;
    }

    const cleanId = String(id).replace('db-', '');
    const mapDbEvent = (dbFound) => ({
      id: `db-${dbFound.id}`,
      title: dbFound.title,
      date: dbFound.event_date,
      endDate: dbFound.event_end_date,
      tag: dbFound.event_type,
      time: dbFound.event_time,
      location: dbFound.location,
      format: dbFound.format,
      is_rated: dbFound.is_rated !== false,
      shortDesc: dbFound.short_description,
      fullDesc: dbFound.event_briefing,
      registration_deadline: dbFound.registration_deadline || null,
    });

    if (Array.isArray(globalCache.events)) {
      const cachedMatch = globalCache.events.find(e => String(e.id) === cleanId);
      if (cachedMatch) {
        setEvent(mapDbEvent(cachedMatch));
        setLoading(false);
        return;
      }
    }

    const fetchEvent = async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/api/events`);
        if (response.ok) {
          const dbEvents = await response.json();
          globalCache.events = dbEvents;
          const dbFound = dbEvents.find(e => String(e.id) === cleanId);
          if (dbFound) {
            setEvent(mapDbEvent(dbFound));
          }
        }
      } catch (err) {
        console.error("Error fetching event for registration:", err);
      } finally {
        setLoading(false);
      }
    };
    fetchEvent();
  }, [id]);

  useEffect(() => {
    const email = localStorage.getItem('logged_in_user_email');
    const token = localStorage.getItem('chess-club-jwt');
    if (!email || !token) return;

    fetch(`${API_BASE_URL}/api/user/profile/${encodeURIComponent(email)}`, {
      headers: { Authorization: `Bearer ${token}` }
    })
      .then((response) => response.ok ? response.json() : Promise.reject(new Error('Profile unavailable')))
      .then((profile) => setFormData((current) => ({
        ...current,
        name: profile.name || '',
        rollNo: profile.rollNo || profile.rollno || '',
        phone: profile.contact || '',
        email: profile.email || email,
        chesscom: profile.chesscom || ''
      })))
      .catch(() => setSubmitError('Unable to load your verified profile. Please refresh or update your profile.'));
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setIsSubmitting(true);
    setSubmitError('');

    try {
      const token = localStorage.getItem('chess-club-jwt');
      const eventId = String(event.id).replace('db-', '');
      const response = await fetch(`${API_BASE_URL}/api/events/${eventId}/registrations`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`
        },
        body: JSON.stringify({ remarks: formData.remarks })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Registration failed.');

      const savedParticipations = JSON.parse(localStorage.getItem('chess-club-participations') || '[]');
      if (!savedParticipations.find(p => p.eventId === event.id)) {
        savedParticipations.push({
          id: `rsvp_${Date.now()}`,
          eventId: event.id,
          title: event.title,
          date: event.date,
          time: event.time,
          tag: event.tag,
          registeredAt: new Date().toISOString()
        });
        localStorage.setItem('chess-club-participations', JSON.stringify(savedParticipations));
      }

      setIsSubmitting(false);
      setIsSubmitted(true);
      confetti({
        particleCount: 150,
        spread: 70,
        origin: { y: 0.6 },
        colors: ['#f2ca50', '#d4af37', '#ffffff', '#1c1b1b'] 
      });
    } catch (error) {
      setSubmitError(error.message);
      setIsSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="flex justify-center items-center py-20 min-h-screen">
        <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (!event) {
    return (
      <div className="px-12 py-20 max-w-3xl mx-auto text-center min-h-screen">
        <h2 className="text-3xl font-serif text-on-surface mb-4">Event Not Found</h2>
        <Link to="/events" className="text-primary hover:underline font-label uppercase tracking-widest text-xs">Return to Directory</Link>
      </div>
    );
  }

  const countdown = formatRegCountdown(event.registration_deadline, nowMs);
  const isDeadlineClosed = Boolean(countdown && countdown.expired);

  return (
    <div className="px-6 md:px-12 py-12 max-w-4xl mx-auto min-h-screen flex flex-col">
      <Link to="/events" className="group inline-flex items-center gap-2 text-on-surface-variant hover:text-primary transition-colors text-[10px] font-label uppercase tracking-widest mb-10 w-fit">
        <span className="material-symbols-outlined text-sm group-hover:-translate-x-1 transition-transform">arrow_back</span>
        Back to Events
      </Link>

      <div className="mb-10">
        <h1 className="text-3xl md:text-5xl font-serif text-on-surface leading-tight mb-4">{event.title}</h1>
        <div className="flex flex-wrap items-center gap-3 text-[10px] font-label uppercase tracking-widest font-bold text-on-surface-variant">
          <span className="text-on-surface">{event.date}</span>
          <span>•</span>
          <span>{event.time}</span>
          <span>•</span>
          <span className="truncate">{event.location}</span>
          {event.format && (
            <>
              <span>•</span>
              <span className="text-primary truncate">{event.format}</span>
            </>
          )}
        </div>
        <div className="mt-4 inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border text-xs font-mono font-bold tracking-wider bg-surface-container-low border-outline-variant/20">
          {isDeadlineClosed ? (
            <span className="text-red-400">Registration Closed</span>
          ) : countdown ? (
            <span className="text-primary">Registration Closes In: {countdown.label}</span>
          ) : (
            <span className="text-on-surface-variant">Registration Open • Indefinite Deadline</span>
          )}
        </div>
      </div>

      <div className="bg-surface-container border border-[#4d4635]/20 rounded-2xl p-8 md:p-12 shadow-2xl relative overflow-hidden">
        {/* Glow Effects */}
        <div className="absolute top-0 right-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl pointer-events-none"></div>

        {isSubmitted ? (
          /* SUCCESS STATE */
          <div className="h-full flex flex-col items-center justify-center text-center py-10 animate-in fade-in zoom-in duration-500">
            <div className="w-20 h-20 rounded-full bg-primary/10 border-2 border-primary flex items-center justify-center mb-6 text-primary shadow-[0_0_30px_rgba(212,175,55,0.2)]">
              <span className="material-symbols-outlined text-4xl">check</span>
            </div>
            <h2 className="text-3xl font-serif text-on-surface mb-3">Registration Confirmed</h2>
            <p className="text-sm text-on-surface-variant max-w-sm leading-relaxed mb-8">
              {event.is_rated === false
                ? 'You are registered for this tournament. Check your name in the registered players list below.'
                : 'You are registered for this tournament. Please check your name in the live standings.'}
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3">
              <Link
                to={`/events/pairings/${String(event.id).replace('db-', '')}`}
                className="px-7 py-3 bg-primary text-on-primary hover:bg-[#d4af37] transition-all rounded-lg text-xs font-bold uppercase tracking-widest"
              >
                {event.is_rated === false ? 'View Registered Players' : 'View Live Standings'}
              </Link>
              <Link
                to="/events"
                className="px-7 py-3 bg-[#1c1b1b] border border-outline-variant/30 text-on-surface hover:border-primary/50 hover:text-primary transition-all rounded-lg text-xs font-bold uppercase tracking-widest"
              >
                Return to Events
              </Link>
            </div>
          </div>
        ) : (
          /* FORM STATE */
          <form onSubmit={handleSubmit} className="relative z-10 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-6">

            {submitError && (
              <div className="md:col-span-2 text-red-500 text-sm bg-red-500/10 p-3 rounded-lg">
                {submitError}
              </div>
            )}

            <div className="space-y-4">
              <div>
                <label className="block text-[10px] font-label uppercase tracking-widest text-on-surface-variant mb-1.5 focus-within:text-primary transition-colors">Full Name</label>
                <input
                  type="text"
                  required
                  readOnly
                  placeholder="e.g. Inesh Aggarwal"
                  value={formData.name}
                  className="w-full bg-[#131313] border border-[#4d4635]/30 rounded-lg px-4 py-3 text-sm text-on-surface-variant focus:outline-none transition-colors"
                />
              </div>

              <div>
                <label className="block text-[10px] font-label uppercase tracking-widest text-on-surface-variant mb-1.5 focus-within:text-primary transition-colors">Institute Roll Number</label>
                <input
                  type="text"
                  required
                  readOnly
                  placeholder="e.g. 210123"
                  value={formData.rollNo}
                  className="w-full bg-[#131313] border border-[#4d4635]/30 rounded-lg px-4 py-3 text-sm text-on-surface-variant focus:outline-none transition-colors"
                />
              </div>

              <div>
                <label className="block text-[10px] font-label uppercase tracking-widest text-on-surface-variant mb-1.5 focus-within:text-primary transition-colors">IITK Email ID</label>
                <input
                  type="email"
                  required
                  readOnly
                  placeholder="e.g. member@iitk.ac.in"
                  value={formData.email}
                  className="w-full bg-[#131313] border border-[#4d4635]/30 rounded-lg px-4 py-3 text-sm text-on-surface-variant focus:outline-none transition-colors"
                />
              </div>
            </div>

            <div className="space-y-4 flex flex-col justify-between">
              <div className="space-y-4">
                <div>
                  <label className="block text-[10px] font-label uppercase tracking-widest text-on-surface-variant mb-1.5 focus-within:text-primary transition-colors">
                    Contact Number
                  </label>
                  <input
                    type="tel"
                    required
                    readOnly
                    placeholder="e.g. 9876543210"
                    value={formData.phone}
                    className="w-full bg-[#131313] border border-[#4d4635]/30 rounded-lg px-4 py-3 text-sm text-on-surface-variant focus:outline-none transition-colors"
                  />
                </div>

                <div>
                  <label className="block text-[10px] font-label uppercase tracking-widest text-on-surface-variant mb-1.5 focus-within:text-primary transition-colors">
                    Chess.com Username / ID
                  </label>
                  <input
                    type="text"
                    required
                    readOnly
                    placeholder="Not Set (Configure in Profile)"
                    value={formData.chesscom}
                    className="w-full bg-[#131313] border border-[#4d4635]/30 rounded-lg px-4 py-3 text-sm text-on-surface-variant focus:outline-none transition-colors"
                  />
                </div>
              </div>

              <div className="pt-2">
                <button
                  type="submit"
                  disabled={isSubmitting || isDeadlineClosed}
                  className={`w-full bg-gradient-to-r from-[#f2ca50] to-[#d4af37] text-[#3c2f00] font-bold py-4 rounded-lg text-xs uppercase tracking-widest outline-none transition-all ${
                    isDeadlineClosed
                      ? 'opacity-40 cursor-not-allowed'
                      : isSubmitting
                        ? 'opacity-80 scale-[0.98]'
                        : 'hover:scale-[1.02] shadow-[0_10px_20px_rgba(212,175,55,0.15)]'
                  }`}
                >
                  {isDeadlineClosed ? 'Registration Closed' : isSubmitting ? 'Transmitting Data...' : 'Confirm Registration'}
                </button>
              </div>
            </div>

          </form>
        )}
      </div>
    </div>
  );
};

export default EventRegistration;
