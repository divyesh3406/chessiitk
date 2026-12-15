import { useState, useEffect, useRef } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { createPortal } from 'react-dom';
import { API_BASE_URL } from '../config'; 
import { useAuth } from '../context/AuthContext';
import { globalCache } from '../utils/cache';
import RatingProgressionChart from '../components/RatingProgressionChart';
import userAvatar from '../assets/new_user_avatar.png';

const formatEventDateRange = (startIso, endIso) => {
  if (!startIso) return '';
  const fmt = (iso) => {
    const d = new Date(`${iso}T00:00:00`);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  };
  if (!endIso || endIso === startIso) return fmt(startIso);
  return `${fmt(startIso)} – ${fmt(endIso)}`;
};

const UserProfile = () => {
  
  // Extract the authenticated session email dynamically from context rather than localstorage
  const { user, logout } = useAuth();
  const userEmail = user?.email;
  
  const hasJwtToken = Boolean(localStorage.getItem('chess-club-jwt'));
  const cachedProfile = globalCache.profile;
  const [profile, setProfile] = useState(cachedProfile || {
    name: "",
    rollno: "",
    contact: "",
    email: "",
    secondary_email: "",
    chesscom: "",
    avatar: userAvatar
  });
  const [isLoading, setIsLoading] = useState(hasJwtToken && !cachedProfile);
  const [isEditing, setIsEditing] = useState(false);
  const [error, setError] = useState(hasJwtToken ? '' : 'Please log in to view your profile properties.');
  const [stats, setStats] = useState(null);
  const [statsLoading, setStatsLoading] = useState(hasJwtToken);
  const [statsError, setStatsError] = useState('');
  const [activeStatsTab, setActiveStatsTab] = useState('overview');
  const fileInputRef = useRef(null);

  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deletePassword, setDeletePassword] = useState('');
  const [isDeleting, setIsDeleting] = useState(false);
  const [showOtpModal, setShowOtpModal] = useState(false);
  const [secondaryOtp, setSecondaryOtp] = useState('');

  const navigate = useNavigate();

  

  useEffect(() => {
    const jwtToken = localStorage.getItem('chess-club-jwt');
    if (!jwtToken || !userEmail) return;

    let active = true;

    const loadProfileAndStats = async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/api/user/profile/${encodeURIComponent(userEmail)}`, {
          method: 'GET',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${jwtToken}` // 🔒 Pass the bearer authorization key safely here!
          }
        });

        if (response.status === 401 || response.status === 403) {
          if (active) {
            logout();
            navigate('/login');
          }
          return;
        }

        if (!response.ok) throw new Error("Could not retrieve profile properties");

        const data = await response.json();
        const updatedProfile = {
          ...data,
          rollno: data.rollno || data.roll_no || "",
          avatar: data.avatar || userAvatar
        };
        if (active) {
          setProfile(updatedProfile);
          globalCache.profile = updatedProfile;
          setIsLoading(false);
        }
      } catch (err) {
        console.error(err);
        if (active) {
          if (!globalCache.profile) {
            setError("Failed loading profile from server.");
          }
          setIsLoading(false);
        }
      }

      try {
        const res = await fetch(`${API_BASE_URL}/api/user/profile/${encodeURIComponent(userEmail)}/stats`, {
          method: 'GET',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${jwtToken}`
          }
        });
        if (!res.ok) {
          throw new Error('Could not load player stats.');
        }
        const statsData = await res.json();
        if (active) {
          setStats(statsData);
          setStatsError('');
        }
      } catch (err) {
        console.error('Player stats load failed:', err);
        if (active) {
          setStatsError('Could not load rating stats and tournament history.');
        }
      } finally {
        if (active) {
          setStatsLoading(false);
        }
      }
    };

    loadProfileAndStats();
    return () => {
      active = false;
    };
  }, [userEmail, logout, navigate]);

  const handleSave = async () => {
    setError('');
    const token = localStorage.getItem('chess-club-jwt');

    const originalSecondary = (globalCache.profile?.secondary_email || '').trim().toLowerCase();
    const currentSecondary = (profile.secondary_email || '').trim().toLowerCase();
    const hasSecondaryEmailChanged = currentSecondary !== originalSecondary;

    if (hasSecondaryEmailChanged) {
      if (!profile.secondary_email?.trim()) {
        setError("Secondary recovery email is required.");
        return;
      }
      if (profile.secondary_email.trim().toLowerCase() === profile.email.toLowerCase()) {
        setError("Secondary email must be different from your primary email.");
        return;
      }

      // Check if it's an IITK email and ends with two digits
      const isIITK = (m) => m.toLowerCase().endsWith('@iitk.ac.in');
      const isValidIITK = (m) => /\d{2}@iitk\.ac\.in$/i.test(m.trim());
      if (isIITK(profile.secondary_email) && !isValidIITK(profile.secondary_email)) {
        setError("Secondary IITK email must contain your 2-digit year identifier before @iitk.ac.in (e.g. username25@iitk.ac.in).");
        return;
      }

      setIsLoading(true);
      try {
        const otpRes = await fetch(`${API_BASE_URL}/api/user/profile/send-secondary-otp`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${token}`
          },
          body: JSON.stringify({
            email: profile.email,
            secondary_email: profile.secondary_email.trim()
          })
        });

        const otpData = await otpRes.json();
        if (!otpRes.ok) {
          setError(otpData.error || "Failed to send verification code to your new secondary email.");
          setIsLoading(false);
          return;
        }

        // Show OTP modal
        setShowOtpModal(true);
      } catch (err) {
        console.error("Secondary OTP Error:", err);
        setError("Unable to connect to the server.");
      } finally {
        setIsLoading(false);
      }
      return;
    }

    // Normal profile save
    try {
      const response = await fetch(`${API_BASE_URL}/api/user/profile/update`, {
        method: 'PUT',
        headers: { 
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
         },
        body: JSON.stringify({
          email: profile.email,
          name: profile.name,
          rollNo: profile.rollno, // maps frontend 'rollno' to backend 'rollNo'
          contact: profile.contact,
          avatar: profile.avatar
        }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Failed saving database modifications");
      
      const updatedProfile = {
        ...profile,
        name: profile.name,
        rollno: profile.rollno,
        contact: profile.contact,
        avatar: profile.avatar
      };
      globalCache.profile = updatedProfile;
      setIsEditing(false);
      setError('');
    } catch (err) {
      console.error(err);
      setError(err.message || "Unable to save adjustments to server database.");
    }
  };

  const handleVerifyAndSave = async (e) => {
    if (e) e.preventDefault();
    setError('');
    setIsLoading(true);
    const token = localStorage.getItem('chess-club-jwt');

    try {
      const response = await fetch(`${API_BASE_URL}/api/user/profile/update`, {
        method: 'PUT',
        headers: { 
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
         },
        body: JSON.stringify({
          email: profile.email,
          name: profile.name,
          rollNo: profile.rollno,
          contact: profile.contact,
          avatar: profile.avatar,
          secondary_email: profile.secondary_email.trim(),
          otp: secondaryOtp.trim()
        }),
      });

      const data = await response.json();
      if (!response.ok) {
        setError(data.error || "Verification failed.");
        setIsLoading(false);
        return;
      }
      
      const updatedProfile = {
        ...profile,
        name: profile.name,
        rollno: profile.rollno,
        contact: profile.contact,
        avatar: profile.avatar,
        secondary_email: profile.secondary_email.trim()
      };
      globalCache.profile = updatedProfile;
      setIsEditing(false);
      setShowOtpModal(false);
      setSecondaryOtp('');
      setError('');
    } catch (err) {
      console.error("Secondary verification save error:", err);
      setError("Unable to save adjustments to server database.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleImageUpload = (e) => {
    const file = e.target.files[0];
    if (file) {
      const reader = new FileReader();
      reader.onloadend = () => {
        setProfile({ ...profile, avatar: reader.result });
      };
      reader.readAsDataURL(file);
    }
  };

  const handleDeleteAccount = async (e) => {
    e.preventDefault();
    setError('');
    setIsDeleting(true);
    
    const token = localStorage.getItem('chess-club-jwt');

    try {
      const response = await fetch(`${API_BASE_URL}/api/user/profile/delete`, {
        method: 'DELETE',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify({
          email: userEmail,
          password: deletePassword
        })
      });

      const data = await response.json();

      if (!response.ok) {
        setError(data.error || "Failed to delete account.");
        setIsDeleting(false);
      } else {
        // Clear out the modal layout configurations
        setShowDeleteModal(false);
        // Log the user out immediately since their credentials no longer exist
        logout(); 
        navigate('/login');
      }
    } catch (err) {
      console.error("Deletion Error:", err);
      setError("Failed to connect to the authentication server.");
      setIsDeleting(false);
    }
  };


  if (error) {
  return (
    <div className="px-12 py-12 max-w-md mx-auto text-center">
      <div className="text-red-500 text-sm bg-red-500/10 p-4 rounded-xl font-semibold border border-red-500/20">
        {error}
      </div>
    </div>
  );
  }
  if (isLoading && !profile?.email) {
    return <div className="text-center p-12 text-on-surface">Loading Profile...</div>;
  }

  const displayCurrentRating = stats?.current_rating ?? Math.round(profile.iitk_rating ?? 1000);
  const displayIsProvisional = stats?.is_provisional ?? ((profile.iitk_rd ?? 350) > 110);
  const displayPeakRating = stats?.peak_rating ?? displayCurrentRating;
  const winsCount = stats?.wins ?? 0;
  const lossesCount = stats?.losses ?? 0;
  const drawsCount = stats?.draws ?? 0;
  const totalGames = stats?.total_games ?? 0;
  const winRate = stats?.win_rate ?? 0;
  const tournamentHistory = stats?.tournament_history ?? [];
  const ratingProgression = stats?.rating_progression ?? [];

  return (
    <div className="px-4 sm:px-8 lg:px-12 py-10 max-w-7xl mx-auto">
      {error && <div className="mb-6 text-red-500 text-sm bg-red-500/10 p-3 rounded-lg text-center font-semibold">{error}</div>}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        {/* LEFT COLUMN: PLAYER DETAILS */}
        <div className="lg:col-span-4 space-y-8">
          <div className="bg-gradient-to-b from-[#201f1f] to-[#131313] rounded-3xl p-8 border border-[#4d4635]/20 shadow-[0_20px_50px_rgba(0,0,0,0.5)] relative overflow-hidden group">
          <div className="absolute top-0 right-0 w-48 h-48 bg-[#d4af37]/10 rounded-bl-full blur-3xl transition-opacity duration-700"></div>
          
          <div className="flex flex-col items-center text-center relative z-10">
            <div className="relative mb-6">
              <div 
                className={`w-32 h-32 rounded-2xl border border-outline-variant/30 overflow-hidden shadow-2xl relative ${isEditing ? 'cursor-pointer ring-2 ring-primary ring-offset-4 ring-offset-[#131313]' : 'ring-1 ring-white/10'}`}
                onClick={() => isEditing && fileInputRef.current?.click()}
              >
                <img 
                  alt="Player Profile Avatar" 
                  className={`w-full h-full object-cover transition-all duration-500 ${isEditing ? 'brightness-50' : 'brightness-90 group-hover:brightness-100'}`}
                  src={profile.avatar}
                />
                {isEditing && (
                  <div className="absolute inset-0 flex flex-col items-center justify-center text-white opacity-80 hover:opacity-100 transition-opacity">
                    <span className="material-symbols-outlined mb-1 text-2xl">photo_camera</span>
                    <span className="text-[10px] uppercase tracking-widest font-bold">Replace</span>
                  </div>
                )}
              </div>

              <input 
                type="file" 
                ref={fileInputRef}
                className="hidden" 
                accept="image/*"
                onChange={handleImageUpload}
              />
            </div>
            
            <div className="mt-4 mb-6 w-full flex flex-col items-center">
              {isEditing ? (
                <input 
                  type="text" 
                  value={profile.name}
                  onChange={(e) => setProfile({...profile, name: e.target.value})}
                  className="text-3xl font-serif text-center bg-transparent border-b-2 border-primary/50 text-white mb-2 pb-1 focus:outline-none focus:border-primary transition-colors w-full"
                  placeholder="Full Name"
                />
              ) : (
                <h2 className="text-3xl font-serif text-on-surface mb-2 tracking-tight drop-shadow-md">{profile.name}</h2>
              )}
            </div>

            {/* User Meta Data Box */}
            <div className="w-full bg-[#131313]/80 rounded-xl mb-8 border border-outline-variant/5 shadow-inner backdrop-blur-md p-5 py-6">
              {isEditing ? (
                <div className="flex flex-col gap-4">
                  <input 
                    type="text" 
                    value={profile.rollno}
                    onChange={(e) => setProfile({...profile, rollno: e.target.value})}
                    className="text-[11px] font-label uppercase tracking-widest bg-transparent border-b border-outline-variant/30 text-on-surface pb-1 focus:outline-none focus:border-primary w-full transition-colors text-center"
                    placeholder="Roll Number"
                  />
                  <input 
                    type="text" 
                    value={profile.contact}
                    onChange={(e) => setProfile({...profile, contact: e.target.value})}
                    className="text-[11px] font-label uppercase tracking-widest bg-transparent border-b border-outline-variant/30 text-on-surface pb-1 focus:outline-none focus:border-primary w-full transition-colors text-center"
                    placeholder="Contact Number"
                  />
                  {/* EMAIL INPUT: Locked down with 'disabled' flag */}
                  <div className="w-full relative">
                    <input 
                      type="email" 
                      value={profile.email}
                      disabled
                      className="text-[11px] font-label uppercase tracking-widest bg-transparent border-b border-outline-variant/10 text-on-surface-variant/40 pb-1 focus:outline-none w-full text-center cursor-not-allowed select-none"
                      placeholder="IITK Email ID"
                    />
                    <span className="absolute right-2 bottom-1.5 text-[14px] text-on-surface-variant/30 material-symbols-outlined">lock</span>
                  </div>

                  {/* SECONDARY EMAIL INPUT: Now editable */}
                  <div className="w-full relative">
                    <input 
                      type="email" 
                      value={profile.secondary_email || ''}
                      onChange={(e) => setProfile({...profile, secondary_email: e.target.value})}
                      className="text-[11px] font-label uppercase tracking-widest bg-transparent border-b border-outline-variant/30 text-on-surface pb-1 focus:outline-none focus:border-primary w-full transition-colors text-center"
                      placeholder="Secondary Email ID"
                    />
                  </div>

                  {/* CHESS.COM INPUT: Locked down with 'disabled' flag */}
                  <div className="w-full relative">
                    <input 
                      type="text" 
                      value={profile.chesscom}
                      disabled
                      className="text-[11px] font-label uppercase tracking-widest bg-transparent border-b border-outline-variant/10 text-primary/40 pb-1 focus:outline-none w-full text-center cursor-not-allowed select-none"
                      placeholder="Chess.com ID"
                    />
                    <span className="absolute right-2 bottom-1.5 text-[14px] text-primary/30 material-symbols-outlined">lock</span>
                  </div>
                </div>
              ) : (
                <div className="flex flex-col gap-4">
                  <div className="flex justify-between items-center text-left">
                    <span className="text-[10px] uppercase tracking-widest text-on-surface-variant font-bold">Roll No</span>
                    <span className="text-[11px] text-on-surface font-mono">{profile.rollno || "-"}</span>
                  </div>
                  <div className="flex justify-between items-center text-left">
                    <span className="text-[10px] uppercase tracking-widest text-on-surface-variant font-bold">Contact</span>
                    <span className="text-[11px] text-on-surface font-mono">{profile.contact || "-"}</span>
                  </div>
                  <div className="flex justify-between items-center text-left">
                    <span className="text-[10px] uppercase tracking-widest text-on-surface-variant font-bold">Email</span>
                    <span className="text-[11px] text-on-surface font-mono flex-shrink truncate max-w-[140px]">{profile.email || "-"}</span>
                  </div>
                  <div className="flex justify-between items-center text-left">
                    <span className="text-[10px] uppercase tracking-widest text-on-surface-variant font-bold">Secondary Email</span>
                    <span className="text-[11px] text-on-surface font-mono flex-shrink truncate max-w-[140px]">{profile.secondary_email || "-"}</span>
                  </div>
                  <div className="flex justify-between items-center gap-4 text-left pt-2 border-t border-outline-variant/10 min-w-0">
                    <span className="text-[10px] uppercase tracking-widest text-on-surface-variant font-bold flex-shrink-0">IITK Rating</span>
                    <span className="text-xs text-primary font-mono font-bold tracking-wider text-right">
                      {Math.round(profile.iitk_rating ?? 1000)}{(profile.iitk_rd ?? 350) > 110 ? '?' : ''}
                    </span>
                  </div>
                  <div className="flex justify-between items-center gap-4 text-left pt-2 border-t border-outline-variant/10 min-w-0">
                    <span className="text-[10px] uppercase tracking-widest text-on-surface-variant font-bold flex-shrink-0">Chess.com</span>
                    <span 
                      title={profile.chesscom} // Native browser hover tooltip helper
                      className="text-xs text-primary font-mono tracking-widest truncate max-w-[160px] text-right"
                    >
                      {profile.chesscom || "-"}
                    </span>
                  </div>
                </div>
              )}
            </div>

            {isEditing ? (
              <button 
                onClick={handleSave}
                className="w-full bg-primary text-on-primary py-3.5 rounded-xl font-bold text-sm tracking-widest uppercase shadow-[0_10px_20px_rgba(212,175,55,0.2)] hover:scale-[1.02] active:scale-[0.98] transition-all outline-none"
              >
                Save Changes
              </button>
            ) : (
              <button 
                onClick={() => setIsEditing(true)}
                className="w-full bg-[#f2ca50] hover:bg-[#d4af37] text-[#3c2f00] py-3.5 rounded-xl font-bold text-sm tracking-widest uppercase shadow-lg hover:-translate-y-1 transition-all outline-none"
              >
                Edit Profile
              </button>
            )}
            {!isEditing && (
              <button 
                onClick={() => setShowDeleteModal(true)}
                className="w-full mt-4 bg-red-600/10 hover:bg-red-600 text-red-500 hover:text-white border border-red-500/20 py-2.5 rounded-xl font-bold text-xs tracking-widest uppercase transition-all outline-none"
              >
                Delete Account
              </button>
            )}
          </div>
        </div>
        </div>

        {/* RIGHT COLUMN: PLAYER STATS + MINI NAVBAR */}
        <div className="lg:col-span-8">
          <div className="bg-gradient-to-b from-[#201f1f] to-[#131313] rounded-3xl p-6 sm:p-8 border border-[#4d4635]/20 shadow-[0_20px_50px_rgba(0,0,0,0.5)] relative overflow-hidden">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-6 border-b border-outline-variant/15">
              <div>
                <div className="text-[10px] font-mono uppercase tracking-[0.22em] text-primary font-bold">
                  IITK Chess Profile
                </div>
                <h2 className="text-2xl sm:text-3xl font-serif text-on-surface tracking-tight mt-0.5">
                  Player Stats
                </h2>
              </div>

              {/* Mini Navbar */}
              <nav
                aria-label="Player stats sections"
                className="inline-flex items-center p-1 rounded-2xl bg-[#131313] border border-outline-variant/20 self-start sm:self-auto"
              >
                <button
                  type="button"
                  onClick={() => setActiveStatsTab('overview')}
                  className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold uppercase tracking-wider transition-all cursor-pointer ${
                    activeStatsTab === 'overview'
                      ? 'bg-primary text-on-primary shadow-md'
                      : 'text-on-surface-variant hover:text-on-surface'
                  }`}
                >
                  <span className="material-symbols-outlined text-base">insights</span>
                  Player Details
                </button>
                <button
                  type="button"
                  onClick={() => setActiveStatsTab('history')}
                  className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold uppercase tracking-wider transition-all cursor-pointer ${
                    activeStatsTab === 'history'
                      ? 'bg-primary text-on-primary shadow-md'
                      : 'text-on-surface-variant hover:text-on-surface'
                  }`}
                >
                  <span className="material-symbols-outlined text-base">emoji_events</span>
                  Tournament History
                  {tournamentHistory.length > 0 && (
                    <span
                      className={`text-[10px] font-mono px-1.5 py-0.5 rounded-full ${
                        activeStatsTab === 'history'
                          ? 'bg-black/20 text-on-primary'
                          : 'bg-primary/15 text-primary'
                      }`}
                    >
                      {tournamentHistory.length}
                    </span>
                  )}
                </button>
              </nav>
            </div>

            {statsLoading && !stats ? (
              <div className="py-20 flex flex-col items-center justify-center gap-3 text-on-surface-variant">
                <div className="w-10 h-10 rounded-full border-4 border-primary/20 border-t-primary animate-spin"></div>
                <span className="text-xs font-mono uppercase tracking-widest">Loading player stats...</span>
              </div>
            ) : statsError ? (
              <div className="my-8 bg-red-950/20 border border-red-900/40 rounded-2xl p-6 text-center text-sm text-red-300">
                {statsError}
              </div>
            ) : activeStatsTab === 'overview' ? (
              <div className="pt-6 space-y-6">
                {/* Summary KPI Cards */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                  <div className="bg-[#131313]/85 rounded-2xl p-4 border border-outline-variant/15">
                    <div className="text-[10px] font-mono uppercase tracking-widest text-on-surface-variant font-bold">
                      Current Rating
                    </div>
                    <div className="text-2xl sm:text-3xl font-mono font-bold text-primary mt-1.5">
                      {displayCurrentRating}{displayIsProvisional ? '?' : ''}
                    </div>
                    <div className="text-[11px] text-on-surface-variant/70 mt-1">
                      {displayIsProvisional ? 'Provisional IITK' : 'Established IITK'}
                    </div>
                  </div>

                  <div className="bg-[#131313]/85 rounded-2xl p-4 border border-outline-variant/15">
                    <div className="text-[10px] font-mono uppercase tracking-widest text-on-surface-variant font-bold">
                      Peak Rating
                    </div>
                    <div className="text-2xl sm:text-3xl font-mono font-bold text-white mt-1.5">
                      {displayPeakRating}
                    </div>
                    <div className="text-[11px] text-on-surface-variant/70 mt-1 truncate" title={stats?.peak_event_title || ''}>
                      {stats?.peak_event_title || 'Initial Rating'}
                    </div>
                  </div>

                  <div className="bg-[#131313]/85 rounded-2xl p-4 border border-outline-variant/15">
                    <div className="text-[10px] font-mono uppercase tracking-widest text-on-surface-variant font-bold">
                      Games & Win Rate
                    </div>
                    <div className="text-2xl sm:text-3xl font-mono font-bold text-white mt-1.5">
                      {totalGames}
                    </div>
                    <div className="text-[11px] text-on-surface-variant/70 mt-1">
                      {totalGames > 0 ? `${winRate}% win rate` : 'No rated games yet'}
                    </div>
                  </div>

                  <div className="bg-[#131313]/85 rounded-2xl p-4 border border-outline-variant/15">
                    <div className="text-[10px] font-mono uppercase tracking-widest text-on-surface-variant font-bold">
                      Tournaments
                    </div>
                    <div className="text-2xl sm:text-3xl font-mono font-bold text-white mt-1.5">
                      {tournamentHistory.length}
                    </div>
                    <div className="text-[11px] text-on-surface-variant/70 mt-1">
                      Past IITK events
                    </div>
                  </div>
                </div>

                {/* Wins / Losses / Draws Breakdown */}
                <div className="bg-[#131313]/80 rounded-2xl border border-outline-variant/15 p-5 sm:p-6">
                  <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
                    <div>
                      <h4 className="text-xs font-mono uppercase tracking-widest text-on-surface-variant font-bold">
                        Overall Record (Wins / Losses / Draws)
                      </h4>
                      <p className="text-xs text-on-surface-variant/60 mt-0.5">
                        Across all IITK club tournament games
                      </p>
                    </div>
                    <div className="flex items-center gap-2 font-mono text-xs font-bold">
                      <span className="px-2.5 py-1 rounded-lg bg-emerald-500/15 text-emerald-400 border border-emerald-500/20">
                        {winsCount} W
                      </span>
                      <span className="px-2.5 py-1 rounded-lg bg-rose-500/15 text-rose-400 border border-rose-500/20">
                        {lossesCount} L
                      </span>
                      <span className="px-2.5 py-1 rounded-lg bg-amber-400/15 text-amber-300 border border-amber-400/20">
                        {drawsCount} D
                      </span>
                    </div>
                  </div>

                  {totalGames > 0 ? (
                    <div className="space-y-2">
                      <div className="h-3 w-full rounded-full overflow-hidden bg-[#1e1d1d] flex">
                        {winsCount > 0 && (
                          <div
                            className="bg-emerald-500 h-full transition-all duration-500"
                            style={{ width: `${(winsCount / totalGames) * 100}%` }}
                            title={`Wins: ${winsCount}`}
                          />
                        )}
                        {drawsCount > 0 && (
                          <div
                            className="bg-amber-400 h-full transition-all duration-500"
                            style={{ width: `${(drawsCount / totalGames) * 100}%` }}
                            title={`Draws: ${drawsCount}`}
                          />
                        )}
                        {lossesCount > 0 && (
                          <div
                            className="bg-rose-500 h-full transition-all duration-500"
                            style={{ width: `${(lossesCount / totalGames) * 100}%` }}
                            title={`Losses: ${lossesCount}`}
                          />
                        )}
                      </div>
                      <div className="flex justify-between text-[11px] font-mono text-on-surface-variant/75">
                        <span>Wins: {Math.round((winsCount / totalGames) * 100)}%</span>
                        <span>Draws: {Math.round((drawsCount / totalGames) * 100)}%</span>
                        <span>Losses: {Math.round((lossesCount / totalGames) * 100)}%</span>
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-on-surface-variant/70">
                      Win/loss/draw totals will appear once your tournament games are recorded.
                    </p>
                  )}
                </div>

                {/* Rating Progression Chart */}
                <RatingProgressionChart
                  progression={ratingProgression}
                  currentRating={displayCurrentRating}
                  isProvisional={displayIsProvisional}
                />
              </div>
            ) : (
              <div className="pt-6 space-y-4">
                {tournamentHistory.length === 0 ? (
                  <div className="bg-[#131313]/80 rounded-2xl border border-dashed border-outline-variant/20 p-10 text-center">
                    <span className="material-symbols-outlined text-4xl text-primary/60 mb-3">emoji_events</span>
                    <h4 className="text-base font-serif text-on-surface">No Past IITK Tournaments Yet</h4>
                    <p className="text-xs text-on-surface-variant/75 mt-1.5 max-w-md mx-auto">
                      Once you compete in an IITK Chess Club tournament, your placement, score, and rating change will be archived here.
                    </p>
                    <Link
                      to="/events"
                      className="inline-flex items-center gap-2 mt-5 px-5 py-2.5 rounded-xl bg-primary text-on-primary text-xs font-bold uppercase tracking-wider hover:bg-[#d4af37] transition-colors"
                    >
                      Explore Events
                      <span className="material-symbols-outlined text-base">arrow_forward</span>
                    </Link>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {tournamentHistory.map((item) => (
                      <div
                        key={item.event_id}
                        className="bg-[#131313]/85 rounded-2xl border border-outline-variant/15 hover:border-primary/35 p-5 transition-colors"
                      >
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                          <div className="space-y-1.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <h4 className="text-base font-serif font-bold text-on-surface">
                                {item.title}
                              </h4>
                              {item.format && (
                                <span className="text-[10px] font-mono uppercase tracking-wider px-2 py-0.5 rounded-full bg-surface-container-high text-on-surface-variant border border-outline-variant/20">
                                  {item.format}
                                </span>
                              )}
                            </div>
                            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-on-surface-variant/75 font-mono">
                              {(item.event_date || item.event_end_date) && (
                                <span className="inline-flex items-center gap-1">
                                  <span className="material-symbols-outlined text-sm text-primary/70">calendar_today</span>
                                  {formatEventDateRange(item.event_date, item.event_end_date)}
                                </span>
                              )}
                              {item.games_played > 0 && (
                                <span>
                                  {item.wins}W • {item.losses}L • {item.draws}D ({item.games_played} {item.games_played === 1 ? 'game' : 'games'})
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                            {item.rank !== null && item.rank !== undefined && (
                              <span className="px-3 py-1 rounded-xl bg-primary/15 text-primary border border-primary/25 font-mono text-xs font-bold">
                                #{item.rank}{item.total_players > 0 ? ` / ${item.total_players}` : ''}
                              </span>
                            )}
                            {item.score !== null && item.score !== undefined && (
                              <span className="px-3 py-1 rounded-xl bg-[#1c1b1b] text-on-surface border border-outline-variant/20 font-mono text-xs font-bold">
                                {item.score} pts
                              </span>
                            )}
                            {item.rating_after !== null && item.rating_after !== undefined && (
                              <span
                                className={`px-3 py-1 rounded-xl font-mono text-xs font-bold border ${
                                  item.rating_delta > 0
                                    ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/25'
                                    : item.rating_delta < 0
                                    ? 'bg-rose-500/15 text-rose-400 border-rose-500/25'
                                    : 'bg-surface-container text-on-surface-variant border-outline-variant/20'
                                }`}
                              >
                                {item.rating_before} → {item.rating_after}{' '}
                                ({item.rating_delta > 0 ? `+${item.rating_delta}` : item.rating_delta})
                              </span>
                            )}
                            {item.has_pairings && (
                              <Link
                                to={`/events/pairings/${item.event_id}`}
                                className="inline-flex items-center gap-1 px-3 py-1 rounded-xl bg-surface-container hover:bg-primary hover:text-on-primary text-xs font-bold text-on-surface border border-outline-variant/20 transition-colors"
                              >
                                Pairings
                                <span className="material-symbols-outlined text-sm">open_in_new</span>
                              </Link>
                            )}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
      {/* --- DANGER ZONE: ACCOUNT ERASURE MODAL COMPONENT --- */}
      {showDeleteModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4 animate-fadeIn">
          <div className="bg-[#1c1b1b] max-w-md w-full rounded-2xl p-8 border border-red-500/20 shadow-2xl space-y-6">
            <div className="text-center">
              <span className="material-symbols-outlined text-red-500 text-5xl mb-2 animate-pulse">warning</span>
              <h3 className="text-xl font-serif font-bold text-white">Irreversible Action</h3>
              <p className="text-xs text-on-surface-variant/70 mt-2 leading-relaxed">
                This will permanently delete your Chess Club profile, history, and credentials. This transaction cannot be undone.
              </p>
            </div>

            <form onSubmit={handleDeleteAccount} className="space-y-4">
              <div>
                <label className="block text-[10px] font-bold text-red-400 uppercase tracking-[0.15em] mb-2 ml-1">
                  Type password to confirm
                </label>
                <input
                  type="password"
                  required
                  value={deletePassword}
                  onChange={(e) => setDeletePassword(e.target.value)}
                  className="appearance-none block w-full px-4 py-3 border border-outline-variant/20 bg-surface-container-lowest text-on-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-red-500 focus:border-red-500 text-center text-sm transition-colors"
                  placeholder="••••••••"
                />
              </div>

              <div className="grid grid-cols-2 gap-4 pt-2">
                <button
                  type="button"
                  disabled={isDeleting}
                  onClick={() => { setShowDeleteModal(false); setDeletePassword(''); }}
                  className="w-full bg-surface-container-high hover:bg-surface-container-highest text-on-surface py-3 rounded-xl font-bold text-xs tracking-widest uppercase transition-all"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isDeleting}
                  className="w-full bg-red-600 hover:bg-red-700 text-white py-3 rounded-xl font-bold text-xs tracking-widest uppercase shadow-lg shadow-red-600/10 disabled:opacity-50 transition-all"
                >
                  {isDeleting ? 'Processing...' : 'Delete Permanently'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* --- SECONDARY EMAIL OTP VERIFICATION MODAL --- */}
      {showOtpModal && createPortal(
        <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="bg-[#1c1b1b] max-w-sm w-full rounded-2xl p-8 border border-[#4d4635]/20 shadow-2xl space-y-6">
            <div className="text-center">
              <span className="material-symbols-outlined text-primary text-5xl mb-2">mark_email_read</span>
              <h3 className="text-xl font-serif font-bold text-white">Verify Secondary Email</h3>
              <p className="text-xs text-on-surface-variant/70 mt-2 leading-relaxed">
                We sent a 6-digit verification code to <strong>{profile.secondary_email}</strong>. Please enter it below to confirm your change.
              </p>
            </div>

            <form onSubmit={handleVerifyAndSave} className="space-y-4">
              <div>
                <label className="block text-[10px] font-bold text-primary uppercase tracking-[0.15em] mb-2 ml-1 text-center">
                  Verification Code
                </label>
                <input
                  type="text"
                  required
                  maxLength="6"
                  value={secondaryOtp}
                  onChange={(e) => setSecondaryOtp(e.target.value)}
                  className="appearance-none block w-full px-4 py-3 border border-[#4d4635]/35 bg-surface-container-lowest text-on-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-primary focus:border-primary text-center tracking-[0.4em] font-mono font-bold text-lg transition-colors"
                  placeholder="000000"
                />
              </div>

              {error && <div className="text-red-500 text-xs text-center font-semibold">{error}</div>}

              <div className="grid grid-cols-2 gap-4 pt-2">
                <button
                  type="button"
                  onClick={() => { setShowOtpModal(false); setSecondaryOtp(''); }}
                  className="w-full bg-surface-container-high hover:bg-surface-container-highest text-on-surface py-3 rounded-xl font-bold text-xs tracking-widest uppercase transition-all"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="w-full bg-primary hover:bg-[#d4af37] text-on-primary py-3 rounded-xl font-bold text-xs tracking-widest uppercase shadow-lg transition-all"
                >
                  Verify & Save
                </button>
              </div>
            </form>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
};

export default UserProfile;
